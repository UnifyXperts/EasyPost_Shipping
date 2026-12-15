# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The Phone of the delivery contact on a Shipment.

Carriers such as UPS and FedEx refuse a label without a phone for the recipient. The Phone field shows the
number that goes on the label, so that staff can add it when the Contact and the Address have none. It is
for this Shipment only: a number that is typed here is kept, and it is not saved on the Contact.
"""

import frappe


def set_delivery_phone(doc, method=None):
	"""Shipment validate hook. Fill the Phone from the Ship To Phone, else the Contact, else the Address, else empty.

	A number that somebody typed stays, also when the delivery Address or Contact changes. A number is typed
	when it is not the one that the Contact or the Address gave before: the one that the saved Shipment had,
	or the current one for a new Shipment. Any other number is replaced when the Address or Contact changes.
	"""
	if doc.docstatus != 0 or doc.delivery_to_type != "Customer":
		return

	phone = doc.delivery_contact_phone
	before = doc.get_doc_before_save() or doc
	if phone and phone != get_fetched_phone(before):
		return

	changed = (
		doc.is_new()
		or doc.has_value_changed("delivery_address_name")
		or doc.has_value_changed("delivery_contact_name")
		or doc.has_value_changed("ship_to_phone")
	)
	if phone and not changed:
		return

	# No number is an empty field. The number of the old Contact is not kept for a new one.
	doc.delivery_contact_phone = get_fetched_phone(doc)


def get_fetched_phone(doc) -> str | None:
	"""The Ship To Phone of the order, else the number of the Contact, else of the Address, else none."""
	return (
		(doc.get("ship_to_phone") or "").strip()
		or get_contact_phone(doc.delivery_contact_name)
		or get_address_phone(doc.delivery_address_name)
	)


def get_contact_phone(contact: str | None) -> str | None:
	if not contact:
		return None

	phone = frappe.db.get_value("Contact", contact, ["phone", "mobile_no"], as_dict=True)
	return (phone.phone or phone.mobile_no) if phone else None


def get_address_phone(address: str | None) -> str | None:
	return frappe.db.get_value("Address", address, "phone") if address else None
