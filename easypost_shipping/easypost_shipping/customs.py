# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The customs form of a Shipment to a US military address (APO, FPO, DPO).

EasyPost rates such an address without customs details and refuses to buy the label without them. The form
lists one item for each Delivery Note Item: its quantity, its weight in ounces and its amount in dollars.
The description of every item is the Description of Content of the Shipment, the contents type is the Contents
Type of the Shipment, the EEL or PFC is its Export Filing, and the form is signed in the name of the pickup contact. A Shipment to another country is stopped in shipping.check_no_customs_needed.
"""

import frappe
from frappe import _
from frappe.utils import escape_html, flt

from easypost_shipping.easypost_shipping import payloads
from easypost_shipping.easypost_shipping.parcels import WeightConverter

# The legend for goods of $2,500 or less (15 CFR 30.37(a)). A Shipment made before the Export Filing field has none.
DEFAULT_EXPORT_FILING = "NOEEI 30.37(a)"
EXPORT_FILING_LIMIT = 2500


def is_enabled() -> bool:
	"""EasyPost Settings > Ship to US Military Addresses. It is off by default."""
	return bool(frappe.get_cached_doc("EasyPost Settings").military_shipping_enabled)


@frappe.whitelist()
def military_enabled() -> bool:
	"""For the Shipment form, which makes the Description of Content required only when this is on."""
	return is_enabled()


def check_customs_details(doc, method=None):
	"""Shipment validate hook. The user learns on save, not at Compare Rates, what the form still needs."""
	if doc.docstatus != 0 or not doc.delivery_address_name:
		return

	address = frappe.db.get_value("Address", doc.delivery_address_name, ["state", "city"], as_dict=True) or {}
	# The label goes to the Shipping Label when it has a place, else to the Address.
	address = {
		"state": doc.get("ship_to_state") or address.get("state"),
		"city": doc.get("ship_to_city") or address.get("city"),
	}
	if (
		address
		and payloads.is_military_address(address)
		and doc.get("shipment_delivery_note")
		and is_enabled()
	):
		get_contents(doc)
		warn_about_export_filing(get_customs_items(doc), get_export_filing(doc))


def check_military_enabled():
	"""Stop a rate or a label for a US military address while the setting is off."""
	if is_enabled():
		return

	frappe.throw(
		_(
			"Shipments to a US military address (APO, FPO or DPO) are turned off. Ask a System Manager to turn on Ship to US Military Addresses in EasyPost Settings."
		)
		+ "<br><br>"
		+ _(
			"Or book the label on the carrier site, and click Tools > Add Label Made Elsewhere on this Shipment."
		),
		title=_("Military Address"),
	)


def get_customs(shipment_doc, from_address: dict, to_address: dict) -> dict | None:
	"""The customs details for a US military address, or None for any other route."""
	if not payloads.is_military_address(to_address):
		return None

	check_military_enabled()

	contents_type, explanation = get_contents(shipment_doc)
	items, export_filing = get_customs_items(shipment_doc), get_export_filing(shipment_doc)
	warn_about_export_filing(items, export_filing)
	return payloads.get_customs_info(items, from_address["name"], contents_type, explanation, export_filing)


def get_export_filing(shipment_doc) -> str:
	"""The EEL or PFC of the form: the Export Filing of the Shipment, or the legend for $2,500 or less."""
	return (shipment_doc.get("customs_export_filing") or "").strip() or DEFAULT_EXPORT_FILING


def warn_about_export_filing(items: list[dict], export_filing: str):
	"""Say it when the legend for $2,500 or less is on a form of more. It does not stop the Shipment.

	The limit is per Schedule B number, and the app has no such numbers. So the whole value is compared.
	"""
	value = sum(flt(item["value"]) for item in items)
	if value > EXPORT_FILING_LIMIT and export_filing == DEFAULT_EXPORT_FILING:
		frappe.msgprint(
			_(
				"The customs value is {0}. {1} is for goods of {2} or less. For more, enter the AES ITN of the export filing, or the exemption that applies, in Export Filing."
			).format(
				frappe.format_value(value, {"fieldtype": "Currency"}),
				frappe.bold(DEFAULT_EXPORT_FILING),
				frappe.format_value(EXPORT_FILING_LIMIT, {"fieldtype": "Currency"}),
			),
			title=_("Check the Export Filing"),
			indicator="orange",
		)


def get_contents(shipment_doc) -> tuple[str, str | None]:
	"""The contents type for EasyPost, and its explanation. An empty type is Merchandise, as on a Shipment made before the field."""
	contents_type = payloads.CONTENTS_TYPES[shipment_doc.get("customs_contents_type") or "Merchandise"]
	explanation = (shipment_doc.get("customs_contents_explanation") or "").strip()
	if contents_type == "other" and not explanation:
		frappe.throw(
			_("Enter the Contents Explanation. The customs form needs it when the Contents Type is Other."),
			title=_("Customs Details Needed"),
		)
	return contents_type, explanation or None


def get_customs_items(shipment_doc) -> list[dict]:
	"""One customs item for each Delivery Note Item. It throws for a detail that the form needs and the data lacks."""
	description = (shipment_doc.description_of_content or "").strip()
	if not description:
		frappe.throw(
			_("Enter the Description of Content. The customs form of a US military address needs it."),
			title=_("Customs Details Needed"),
		)

	delivery_notes = [row.delivery_note for row in shipment_doc.shipment_delivery_note if row.delivery_note]
	converter = WeightConverter("Ounce")
	items = []
	for item in frappe.get_all(
		"Delivery Note Item",
		filters={"parent": ["in", delivery_notes], "parenttype": "Delivery Note"},
		fields=["item_code", "qty", "total_weight", "weight_uom", "base_amount"],
		order_by="parent asc, idx asc",
	):
		weight = converter.convert(item.total_weight, item.weight_uom)
		if weight <= 0:
			frappe.throw(
				_(
					"The customs form needs the weight of each item. Set Weight Per Unit on the Item {0}."
				).format(frappe.bold(escape_html(item.item_code))),
				title=_("Customs Details Needed"),
			)
		items.append(
			{
				"description": description,
				"quantity": item.qty,
				"weight": round(weight, 1),
				"value": round(flt(item.base_amount), 2),
				"origin_country": "US",
			}
		)

	if not items:
		frappe.throw(
			_("The customs form needs the items of the Delivery Notes."), title=_("Customs Details Needed")
		)
	return items
