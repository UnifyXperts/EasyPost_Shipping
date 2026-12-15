# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The default pickup contact of a Shipment.

ERPNext sets the pickup contact of a Shipment to the logged-in user, in the new Shipment form and in
Create > Shipment of a Delivery Note. EasyPost Settings can name one contact for all Shipments instead.
The server sets it when a new Shipment is saved, whichever way the Shipment was made.
"""

import frappe
from frappe import _
from frappe.utils import escape_html


def set_default_pickup_contact(doc, method=None):
	"""Shipment validate hook. A new Shipment that picks up from the company gets the default contact."""
	contact = get_default_pickup_contact_name()
	if not contact or not doc.is_new() or doc.pickup_from_type != "Company":
		return

	# ERPNext fills in the logged-in user. A contact that somebody picked by hand stays.
	if doc.pickup_contact_person not in (None, "", frappe.session.user, contact):
		return

	details = get_contact_details(contact)
	if not details:
		frappe.msgprint(
			_(
				"The Default Pickup Contact {0} is missing or disabled. Change it in EasyPost Settings."
			).format(frappe.bold(escape_html(contact))),
			indicator="orange",
			alert=True,
		)
		return

	doc.pickup_contact_person = contact
	doc.pickup_contact_email, doc.pickup_contact = details


@frappe.whitelist(methods=["GET", "POST"])
def get_default_pickup_contact() -> str | None:
	"""For the Shipment form, which sets the contact before the first save."""
	frappe.has_permission("Shipment", "create", throw=True)
	return get_default_pickup_contact_name()


def get_default_pickup_contact_name() -> str | None:
	return frappe.db.get_single_value("EasyPost Settings", "default_pickup_contact") or None


def get_contact_details(user: str) -> tuple[str | None, str] | None:
	"""The email and the text that the form shows, as ERPNext makes them. None for a missing or disabled user."""
	details = frappe.db.get_value(
		"User", user, ["full_name", "email", "phone", "mobile_no", "enabled"], as_dict=True
	)
	if not details or not details.enabled:
		return None

	lines = [details.full_name, details.email, details.phone or details.mobile_no]
	return details.email, "<br>".join(escape_html(line) for line in lines if line)
