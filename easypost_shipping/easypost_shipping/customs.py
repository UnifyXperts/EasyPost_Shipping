# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The customs form of a Shipment to another country, or to a US military address (APO, FPO, DPO).

EasyPost needs customs details for these routes. Each is an option of EasyPost Settings, off by default. The
form lists one item for each Delivery Note Item: its quantity, its weight in ounces, its amount, the Customs
Tariff Number of the Item and its Country of Origin. The description of every item is the Description of
Content of the Shipment, the contents type is the Contents Type of the Shipment, the EEL or PFC is its Export
Filing, and the form is signed in the name of the pickup contact.

An estimate on a Quotation or a Sales Order to another country gets a form made from the items of the order.
"""

import frappe
from erpnext import get_company_currency
from frappe import _
from frappe.utils import flt

from easypost_shipping.easypost_shipping import payloads
from easypost_shipping.easypost_shipping.customs_items import ITEM_FIELDS, CustomsItems

MILITARY, INTERNATIONAL = "military", "international"

# The legend for goods of $2,500 or less (15 CFR 30.37(a)), for goods that leave the US. A Shipment made before
# the Export Filing field has none.
DEFAULT_EXPORT_FILING = "NOEEI 30.37(a)"
EXPORT_FILING_LIMIT = 2500


def is_enabled() -> bool:
	"""EasyPost Settings > Ship to US Military Addresses. It is off by default."""
	return bool(frappe.get_cached_doc("EasyPost Settings").military_shipping_enabled)


def is_international_enabled() -> bool:
	"""EasyPost Settings > Ship to Other Countries. It is off by default."""
	return bool(frappe.get_cached_doc("EasyPost Settings").get("international_shipping_enabled"))


@frappe.whitelist(methods=["GET", "POST"])
def military_enabled() -> bool:
	"""Kept for forms made before customs_settings."""
	return is_enabled()


@frappe.whitelist(methods=["GET", "POST"])
def customs_settings() -> dict:
	"""For the Shipment form, which makes the customs fields required on a route that needs them."""
	return {MILITARY: is_enabled(), INTERNATIONAL: is_international_enabled()}


def get_route(from_address: dict, to_address: dict) -> str | None:
	"""Why this route needs a customs form: MILITARY, INTERNATIONAL, or None for a domestic route."""
	if payloads.is_military_address(to_address):
		return MILITARY
	return payloads.get_customs_reason(from_address, to_address)


def check_customs_details(doc, method=None):
	"""Shipment validate hook. The user learns on save, not at Compare Rates, what the form still needs."""
	if doc.docstatus != 0 or not doc.delivery_address_name or not doc.get("shipment_delivery_note"):
		return

	from_address, to_address = get_route_addresses(doc)
	route = get_route(from_address, to_address)
	if not route or not route_enabled(route):
		return
	if route == INTERNATIONAL and not (from_address["country"] and to_address["country"]):
		return

	get_contents(doc)
	origin = from_address["country"]
	warn_about_export_filing(get_customs_items(doc, origin), get_export_filing(doc, origin))


def get_route_addresses(doc) -> tuple[dict, dict]:
	"""The country of the pickup Address, and the place of the label. The Shipping Label wins over the Address."""
	delivery = (
		frappe.db.get_value("Address", doc.delivery_address_name, ["state", "city", "country"], as_dict=True)
		or {}
	)
	pickup_country = (
		frappe.db.get_value("Address", doc.pickup_address_name, "country")
		if doc.pickup_address_name
		else None
	)
	to_country = doc.get("ship_to_country") or delivery.get("country")
	return (
		{"country": get_country_code(pickup_country)},
		{
			"state": doc.get("ship_to_state") or delivery.get("state"),
			"city": doc.get("ship_to_city") or delivery.get("city"),
			"country": get_country_code(to_country),
		},
	)


def route_enabled(route: str) -> bool:
	return is_enabled() if route == MILITARY else is_international_enabled()


def check_enabled(route: str):
	"""Stop a rate or a label on a route whose setting is off."""
	if route == MILITARY:
		check_military_enabled()
	elif not is_international_enabled():
		frappe.throw(
			_(
				"The delivery address is in another country. Shipments to other countries are turned off. Ask a System Manager to turn on Ship to Other Countries in EasyPost Settings."
			)
			+ "<br><br>"
			+ _(
				"Or book the label on the carrier site, and click Tools > Add Label Made Elsewhere on this Shipment."
			),
			title=_("Shipment to Another Country"),
		)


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
	"""The customs details of a Shipment, or None for a domestic route."""
	route = get_route(from_address, to_address)
	if not route:
		return None

	check_enabled(route)
	origin = from_address.get("country") or "US"
	contents_type, explanation = get_contents(shipment_doc)
	items, export_filing = get_customs_items(shipment_doc, origin), get_export_filing(shipment_doc, origin)
	warn_about_export_filing(items, export_filing)
	return payloads.get_customs_info(items, from_address["name"], contents_type, explanation, export_filing)


def get_order_customs(order_doc, from_address: dict, to_address: dict) -> dict | None:
	"""The customs details of an estimate to another country, made from the items of the order.

	The order has no Description of Content, so each item is described by its Item Name. A military address is
	rated without customs details, as EasyPost allows, and gets None.
	"""
	if get_route(from_address, to_address) != INTERNATIONAL:
		return None

	check_enabled(INTERNATIONAL)
	origin = from_address.get("country") or "US"
	rows = [frappe._dict({field: row.get(field) for field in ITEM_FIELDS}) for row in order_doc.items]
	items = CustomsItems(rows, origin, get_company_currency(order_doc.company)).build()
	return payloads.get_customs_info(items, from_address["name"], export_filing=default_export_filing(origin))


def get_export_filing(shipment_doc, origin: str = "US") -> str | None:
	"""The EEL or PFC of the form: the Export Filing of the Shipment, else the legend for goods that leave the US.

	The field defaults to the legend. Goods that leave another country do not take it, so it is dropped there.
	"""
	export_filing = (shipment_doc.get("customs_export_filing") or "").strip()
	if export_filing == DEFAULT_EXPORT_FILING:
		return default_export_filing(origin)
	return export_filing or default_export_filing(origin)


def default_export_filing(origin: str) -> str | None:
	"""The legend applies to goods that leave the US. Other countries need none from the app."""
	return DEFAULT_EXPORT_FILING if origin == "US" else None


def warn_about_export_filing(items: list[dict], export_filing: str | None):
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


def get_customs_items(shipment_doc, origin: str = "US") -> list[dict]:
	"""One customs item for each Delivery Note Item. It throws for a detail that the form needs and the data lacks."""
	description = (shipment_doc.description_of_content or "").strip()
	if not description:
		frappe.throw(
			_("Enter the Description of Content. The customs form needs it."),
			title=_("Customs Details Needed"),
		)

	delivery_notes = [row.delivery_note for row in shipment_doc.shipment_delivery_note if row.delivery_note]
	rows = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": ["in", delivery_notes], "parenttype": "Delivery Note"},
		fields=ITEM_FIELDS,
		order_by="parent asc, idx asc",
	)
	company = frappe.db.get_value("Delivery Note", delivery_notes[0], "company") if delivery_notes else None
	currency = get_company_currency(company) if company else "USD"
	return CustomsItems(rows, origin, currency, description).build()


def get_country_code(country: str | None) -> str:
	"""The two letters of a Country, or an empty string for none."""
	if not country:
		return ""
	return (frappe.db.get_value("Country", country, "code") or "").upper()
