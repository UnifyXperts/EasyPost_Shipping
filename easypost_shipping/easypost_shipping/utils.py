# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import re

import frappe
from frappe import _
from frappe.utils import escape_html
from frappe.utils.data import get_link_to_form

from easypost_shipping.easypost_shipping.payloads import EASYPOST_PROVIDER

PHONE_PATTERN = r"^\+(?![\s0])[\d\s]+\d$"


def validate_tracking_status(doc, method=None):
	"""EasyPost sets the Tracking Status when it tracks the label. Before a label is bought, nothing can be tracked."""
	if doc.get("tracking_status") and not doc.get("shipment_id") and doc.has_value_changed("tracking_status"):
		frappe.throw(
			_("Tracking Status is set when the label is bought. Remove it to save this Shipment."),
			title=_("Shipment Has No Label"),
		)


def validate_shipment(doc, method=None):
	"""Only Shipments that EasyPost may book. Other Shipments save as in core ERPNext."""
	if doc.get("service_provider") not in (None, "", EASYPOST_PROVIDER):
		return
	if not frappe.db.get_single_value("EasyPost Settings", "enabled"):
		return
	set_shipping_service(doc)
	validate_phone(doc)


def set_shipping_service(doc):
	"""Default the Shipment's service from its first Delivery Note that has one."""
	if doc.get("shipping_service"):
		return
	for row in doc.shipment_delivery_note:
		service = frappe.db.get_value("Delivery Note", row.delivery_note, "shipping_service")
		if service:
			doc.shipping_service = service
			return


def validate_phone(doc):
	phone_number = get_pickup_phone(doc)
	if not phone_number:
		frappe.throw(_("Pickup phone is required. Set it on the pickup Address or the pickup contact."))

	if not re.match(PHONE_PATTERN, phone_number):
		frappe.throw(
			_("Pickup phone {0} must start with '+', followed by digits.").format(bold(phone_number))
		)


def get_pickup_phone(doc) -> str | None:
	"""The shipper phone printed on labels: the pickup Address first, then the contact."""
	address_phone = frappe.db.get_value("Address", doc.pickup_address_name, "phone")
	if address_phone:
		return address_phone
	if doc.pickup_from_type == "Company":
		return frappe.db.get_value("User", doc.pickup_contact_person, "phone")
	return frappe.db.get_value("Contact", doc.pickup_contact_name, "phone")


def get_address(address_name):
	address = frappe.db.get_value(
		"Address",
		address_name,
		[
			"address_title",
			"address_line1",
			"address_line2",
			"city",
			"state",
			"pincode",
			"country",
			"phone",
			"is_residential",
		],
		as_dict=1,
	)
	validate_address(address)

	address.country = address.country.strip()
	address.country_code = get_country_code(address.country)
	address.pincode = address.pincode.replace(" ", "")
	address.city = address.city.strip()

	return address


def get_contact(contact_name):
	"""A missing last name is fine: the label falls back to the company name."""
	fields = ["first_name", "last_name", "email_id", "phone", "mobile_no"]
	contact = frappe.db.get_value("Contact", contact_name, fields, as_dict=1) or frappe._dict()
	if not contact.phone:
		contact.phone = contact.mobile_no
	return contact


def mark_preferred(shipment_prices: list[dict]):
	preferred = set()
	for name in frappe.get_all(
		"Parcel Service Type", filters={"enabled": 1, "show_in_preferred_services_list": 1}, pluck="name"
	):
		doc = frappe.get_cached_doc("Parcel Service Type", name)
		preferred.update((doc.parcel_service.lower(), code) for code in doc.get_service_codes())

	for price in shipment_prices:
		if (price.carrier.lower(), price.service_name) in preferred:
			price.is_preferred = 1
	return shipment_prices


def show_error_alert(action):
	log = frappe.log_error(title="EasyPost Error")
	link_to_log = get_link_to_form("Error Log", log.name, "See what happened.")
	frappe.msgprint(
		msg=_("EasyPost failed while {0}. {1}").format(action, link_to_log), indicator="orange", alert=True
	)


def validate_address(address):
	if not address.country:
		frappe.throw(_("Add a valid country in Address {0}.").format(bold(address.address_title)))

	if not address.pincode or address.pincode.strip() == "":
		frappe.throw(_("Add a valid postal code in Address {0}.").format(bold(address.address_title)))


def get_country_code(country_name):
	country_code = frappe.db.get_value("Country", country_name, "code")
	if not country_code:
		frappe.throw(_("Country {0} has no country code.").format(bold(country_name)))
	return country_code.upper()


def bold(value) -> str:
	"""Bold text for a message. Escaped first, because Desk shows messages as HTML."""
	return frappe.bold(escape_html(value or ""))
