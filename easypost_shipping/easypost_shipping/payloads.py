# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""Pure builders and readers for EasyPost JSON. No HTTP, no settings reads."""

import hashlib
import json
from collections import Counter

import frappe
from frappe import _
from frappe.utils.data import flt

from .tracking_statuses import get_tracking_status

EASYPOST_PROVIDER = "EasyPost"

# EasyPost wants ounces and inches. Known UOM names are listed so the common case needs no DB.
OUNCES_PER = {"Ounce": 1, "Pound": 16, "Kg": 35.27396195, "Gram": 0.03527396195}
INCHES_PER = {"Inch": 1, "Foot": 12, "Centimeter": 1 / 2.54, "Meter": 100 / 2.54}


def get_easypost_address(address, contact, company_name: str | None = None) -> dict:
	name = f"{contact.first_name or ''} {contact.last_name or ''}".strip()
	return {
		"name": name or company_name or address.address_title,
		"company": company_name or address.address_title,
		"street1": address.address_line1,
		"street2": address.address_line2 or "",
		"city": address.city,
		"state": address.state or "",
		"zip": address.pincode,
		"country": address.country_code,
		"phone": address.get("phone") or contact.phone or "",
		"email": contact.email_id or "",
		"residential": bool(address.get("is_residential")),
	}


MILITARY_STATES = {"AA", "AE", "AP"}
MILITARY_CITIES = {"APO", "FPO", "DPO"}


def is_military_address(address: dict) -> bool:
	"""A US military address. EasyPost rates it without customs details, and refuses to buy the label without them."""
	state = (address.get("state") or "").strip().upper()
	city = (address.get("city") or "").strip().upper()
	return state in MILITARY_STATES or state.startswith("ARMED FORCES") or city in MILITARY_CITIES


CONTENTS_TYPES = {
	"Merchandise": "merchandise",
	"Returned Goods": "returned_goods",
	"Documents": "documents",
	"Gift": "gift",
	"Sample": "sample",
	"Other": "other",
}


def get_customs_info(
	items: list[dict],
	signer: str,
	contents_type: str = "merchandise",
	explanation: str | None = None,
	export_filing: str | None = None,
) -> dict:
	"""The customs_info of EasyPost. `explanation` is required by EasyPost when the contents type is other.

	`export_filing` is the eel_pfc: an exemption legend, or the AES ITN of an export filing. EasyPost adds
	NOEEI 30.37(a) by itself for goods of $2,500 or less, and refuses to buy the label above that without one.
	"""
	info = {
		"contents_type": contents_type,
		"restriction_type": "none",
		"customs_certify": True,
		"customs_signer": signer,
		"non_delivery_option": "return",
		"customs_items": items,
	}
	if contents_type == "other":
		info["contents_explanation"] = explanation
	if export_filing:
		info["eel_pfc"] = export_filing
	return info


def get_customs_reason(from_address: dict, to_address: dict) -> str | None:
	"""Why this route needs customs details, or None. The app does not send customs details yet.

	"international" is a delivery to another country. EasyPost says that a route between two countries needs
	them. A US military address has its customs details made by shipping.get_customs.
	"""
	if (to_address.get("country") or "").upper() != (from_address.get("country") or "").upper():
		return "international"
	return None


def apply_ship_to(address: dict, label: dict) -> dict:
	"""Put the Shipping Label of the order on the TO address. `label` is empty for an order without one.

	The Name is the company line and the Attention the person. An empty Address Line 2 is left empty. An empty
	street, city, state, ZIP or country keeps the value of the Address, because EasyPost needs them.
	"""
	if not label:
		return address

	address = dict(address)
	name, attention = label.get("name") or "", label.get("attention") or ""
	if name or attention:
		address["company"], address["name"] = name, attention
	address["street2"] = label.get("street2") or ""
	for key in ("street1", "city", "state", "zip", "country", "email"):
		if label.get(key):
			address[key] = label[key]
	return address


# The codes of the boxes of a FedEx and a UPS label (EasyPost, print_custom_N_code). A reference without a code
# is the REF line.
PO_CODE = "PO"
DEPARTMENT_CODE = "DP"


def get_label_references(
	po: str | None, reference: str | None, department: str | None = None, invoice: str | None = None
) -> dict:
	"""The label options that print each value in its own box. Empty for an order without them.

	The Reference is the first reference (REF), the PO # the second one with the PO code, and the Department the
	third one with the DP code. The Invoice # is EasyPost's invoice_number option, because FedEx has no invoice
	code for a reference.
	"""
	po, reference = (po or "").strip(), (reference or "").strip()
	department, invoice = (department or "").strip(), (invoice or "").strip()
	options = {}
	if reference:
		options["print_custom_1"] = reference
	if po:
		options["print_custom_2"] = po
		options["print_custom_2_code"] = PO_CODE
	if department:
		options["print_custom_3"] = department
		options["print_custom_3_code"] = DEPARTMENT_CODE
	if invoice:
		options["invoice_number"] = invoice
	return options


def get_parcel_list(parcels: list[dict], ounces_per_unit: float, inches_per_unit: float) -> list[dict]:
	"""Expand Shipment Parcel rows (settings units, count) into EasyPost parcels (oz, in)."""
	parcel_list = []
	for idx, parcel in enumerate(parcels, start=1):
		if flt(parcel.get("weight")) <= 0:
			frappe.throw(_("Parcel row {0}: EasyPost needs a weight.").format(idx))

		dimensions = [flt(parcel.get(field)) for field in ("length", "width", "height")]
		if not all(dimensions):
			frappe.throw(
				_("Parcel row {0}: enter length, width and height. Carriers bill by size.").format(idx)
			)

		easypost_parcel = {
			"weight": round(flt(parcel.get("weight")) * ounces_per_unit, 1),
			"length": round(dimensions[0] * inches_per_unit, 1),
			"width": round(dimensions[1] * inches_per_unit, 1),
			"height": round(dimensions[2] * inches_per_unit, 1),
		}
		parcel_list.extend(easypost_parcel.copy() for _copy in range(parcel.get("count") or 1))

	return parcel_list


def filter_rates(rates: list[dict], account_ids: set[str], services: set[tuple[str, str]]) -> list[dict]:
	"""Keep rates from allowed carrier accounts and services. An empty set means no limit."""
	return [
		rate
		for rate in rates
		if (not account_ids or rate.get("carrier_account_id") in account_ids)
		and (not services or (rate["carrier"].lower(), rate["service"]) in services)
	]


def get_service_dict(rate: dict, easypost_id: str) -> frappe._dict:
	return frappe._dict(
		service_provider=EASYPOST_PROVIDER,
		order_id=easypost_id,
		carrier=rate["carrier"],
		service_name=rate["service"],
		total_price=flt(rate["rate"]),
		currency=rate["currency"],
		delivery_days=rate.get("delivery_days") or rate.get("est_delivery_days"),
		is_preferred=0,
		is_locked=0,
	)


def get_shipments(easypost_object: dict) -> list[dict]:
	"""A Shipment is its own only parcel, a Tracker holds its own tracker, and an Order holds one Shipment per parcel."""
	easypost_id = easypost_object.get("id", "")
	if easypost_id.startswith("shp_"):
		return [easypost_object]
	if easypost_id.startswith("trk_"):
		return [{"tracking_code": easypost_object.get("tracking_code"), "tracker": easypost_object}]
	return easypost_object.get("shipments") or []


def is_bought(easypost_object: dict) -> bool:
	shipments = get_shipments(easypost_object)
	return bool(shipments) and all(s.get("postage_label") for s in shipments)


def get_booking(easypost_object: dict) -> dict:
	"""Read the Shipment fields from a bought object. Carrier and service come from EasyPost."""
	shipments = get_shipments(easypost_object)
	rates = [s.get("selected_rate") or {} for s in shipments]
	selected_rate = rates[0] if rates else {}
	return {
		"service_provider": EASYPOST_PROVIDER,
		"shipment_id": easypost_object["id"],
		"carrier": selected_rate.get("carrier"),
		"carrier_service": selected_rate.get("service"),
		"shipment_amount": sum(flt(rate.get("rate")) for rate in rates),
		"awb_number": ", ".join(s["tracking_code"] for s in shipments if s.get("tracking_code")),
		"tracking_url": ", ".join(get_public_urls(shipments)),
	}


def get_tracker_booking(tracker: dict, carrier: str) -> dict:
	"""The Shipment fields for a label that was made outside ERPNext. There is no rate, service or label."""
	return {
		"service_provider": EASYPOST_PROVIDER,
		"shipment_id": tracker["id"],
		"carrier": tracker.get("carrier") or carrier,
		"awb_number": tracker.get("tracking_code"),
		"tracking_url": tracker.get("public_url") or "",
	}


def payment_matches(easypost_object: dict, expected: dict | None) -> bool:
	"""Whether every parcel is billed as expected. None means that the sender pays.

	EasyPost may show the account number masked, so a masked number is not compared.
	"""
	for shipment in get_shipments(easypost_object):
		actual = (shipment.get("options") or {}).get("payment") or {}
		if not expected:
			if actual.get("type") not in (None, "", "SENDER"):
				return False
			continue

		account = str(actual.get("account") or "")
		if actual.get("type") != expected["type"] or (
			account and "*" not in account and account != expected["account"]
		):
			return False
	return True


def get_rate_fingerprint(
	from_address: dict,
	to_address: dict,
	parcels: list[dict],
	payment: dict | None,
	customs: dict | None = None,
	references: dict | None = None,
) -> str:
	"""Identifies what a set of rates was made for. It changes when a detail that goes on the label changes."""
	body = {"from": from_address, "to": to_address, "parcels": parcels, "payment": payment}
	if customs:
		body["customs"] = customs
	if references:
		body["references"] = references
	return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


REFUND_STATUSES = {
	"submitted": "Submitted",
	"refunded": "Refunded",
	"rejected": "Rejected",
	"not_applicable": "Not Applicable",
}


def get_refund_statuses(easypost_object: dict) -> list[str | None]:
	return [shipment.get("refund_status") for shipment in get_shipments(easypost_object)]


def combine_refund_statuses(statuses: list[str | None]) -> str:
	"""One refund status for all parcels. A refund that was refused, or is not done yet, comes first."""
	labels = [REFUND_STATUSES.get(status or "", "Not Applicable") for status in statuses]
	for status in ("Rejected", "Submitted"):
		if status in labels:
			return status
	return "Refunded" if labels and all(label == "Refunded" for label in labels) else "Not Applicable"


def get_label_urls(easypost_object: dict) -> list[str]:
	return [
		s["postage_label"]["label_url"]
		for s in get_shipments(easypost_object)
		if (s.get("postage_label") or {}).get("label_url")
	]


def get_tracking_data(easypost_object: dict) -> dict | None:
	shipments = get_shipments(easypost_object)
	trackers = [s["tracker"] for s in shipments if s.get("tracker")]
	if not trackers:
		return None

	return {
		"awb_number": ", ".join(t["tracking_code"] for t in trackers if t.get("tracking_code")),
		"tracking_status": get_tracking_status([t.get("status") for t in trackers]),
		"tracking_status_info": get_status_info(trackers),
		"tracking_url": ", ".join(get_public_urls(shipments)),
	}


# Tracking Status Info is a Data field on Shipment and Delivery Note, which holds 140 characters.
STATUS_INFO_LENGTH = 140


def get_status_info(trackers: list[dict]) -> str:
	"""Each status detail of the parcels once, with the number of parcels when more than one have it.

	For example "arrived_at_destination (7), out_for_delivery (3)". A text that is still too long for the field
	is cut, and ends with "...". It is only a note: the Tracking Status says where the Shipment is.
	"""
	counts = Counter(t.get("status_detail") or t.get("status") for t in trackers)
	parts = [f"{detail} ({count})" if count > 1 else detail for detail, count in counts.items() if detail]
	return fit(", ".join(parts), STATUS_INFO_LENGTH)


def fit(text: str, length: int) -> str:
	if len(text) <= length:
		return text
	return text[: length - 3].rstrip(", ") + "..."


def find_rate(easypost_object: dict, carrier: str, service: str) -> dict | None:
	return next(
		(
			r
			for r in easypost_object.get("rates") or []
			if r["carrier"] == carrier and r["service"] == service
		),
		None,
	)


def get_public_urls(shipments: list[dict]) -> list[str]:
	return [s["tracker"]["public_url"] for s in shipments if (s.get("tracker") or {}).get("public_url")]
