# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The Sales Order of a Shipment: `custom_sales_order`, with its Customer PO and Marketplace Order ID.

A Shipment gets its Delivery Notes in many ways: Create > Shipment on a Delivery Note, the Delivery
Note table of a new Shipment, or the API. So the link is set on every save, whichever way the Shipment
was made, and the form sets it as soon as a Delivery Note is added.

A Shipment has one link, so it holds the first Sales Order of its Delivery Notes. When the Delivery Notes
are of more than one Sales Order, a message says so. A Shipment without a Delivery Note keeps the Sales
Order that the user selected.

The Customer PO (`po_no`) and the Marketplace Order ID (Marketplace app) are copied from the Sales Order
here, not with `fetch_from`, because a site without the Marketplace app has no such field to fetch.
"""

import frappe
from frappe import _


def set_sales_order(doc, method=None):
	"""Shipment validate hook.

	The Sales Order and the Customer PO can be changed by the user, so a value that was changed stays:
	- The Sales Order is set from the Delivery Notes when it is empty, and when the Delivery Notes changed.
	- The Customer PO is set from the Sales Order when it is empty, and when the Sales Order changed.
	- The Marketplace Order ID is read-only, so it always follows the Sales Order.
	"""
	delivery_notes = [row.delivery_note for row in doc.shipment_delivery_note if row.delivery_note]
	orders = get_sales_orders(delivery_notes)
	if orders:
		if not doc.custom_sales_order or have_delivery_notes_changed(doc, delivery_notes):
			doc.custom_sales_order = orders[0]
		if len(orders) > 1:
			frappe.msgprint(
				_(
					"The Delivery Notes are of more than one Sales Order: {0}. The Sales Order shows {1}."
				).format(", ".join(orders), orders[0]),
				indicator="orange",
				alert=True,
			)

	details = get_order_details(doc.custom_sales_order)
	if not doc.custom_customer_po or has_changed(doc, "custom_sales_order"):
		doc.custom_customer_po = details["customer_po"]
	doc.custom_marketplace_order_id = details["marketplace_order_id"]


def has_changed(doc, fieldname: str) -> bool:
	"""Whether the user changed the field of a saved Shipment. A new Shipment has no earlier value."""
	return not doc.is_new() and doc.has_value_changed(fieldname)


def have_delivery_notes_changed(doc, delivery_notes: list[str]) -> bool:
	before = doc.get_doc_before_save()
	if doc.is_new() or not before:
		return False

	return set(delivery_notes) != {
		row.delivery_note for row in before.shipment_delivery_note if row.delivery_note
	}


@frappe.whitelist()
def get_sales_order_details(delivery_notes: str | list) -> dict | None:
	"""For the Shipment form: the Sales Order of the Delivery Notes, and its details.

	None when the user cannot read every Delivery Note, or the Sales Order. The form then leaves the
	fields as they are, and the server sets them on save.
	"""
	delivery_notes = frappe.parse_json(delivery_notes) if isinstance(delivery_notes, str) else delivery_notes
	if not isinstance(delivery_notes, list) or not all(isinstance(name, str) for name in delivery_notes):
		frappe.throw(_("Delivery Notes must be a list of names."))

	if not all(frappe.has_permission("Delivery Note", "read", name) for name in delivery_notes):
		return None

	orders = get_sales_orders(delivery_notes)
	if not orders:
		return {"sales_orders": [], "sales_order": None, **get_order_details(None)}

	return {"sales_orders": orders, "sales_order": orders[0], **get_form_details(orders[0])}


@frappe.whitelist()
def get_form_details(sales_order: str | None) -> dict:
	"""For the Shipment form, when the user selects a Sales Order. Nothing for one that the user cannot read."""
	if sales_order and not frappe.has_permission("Sales Order", "read", sales_order):
		return get_order_details(None)
	return get_order_details(sales_order)


def get_sales_orders(delivery_notes: list[str]) -> list[str]:
	"""The Sales Orders that the Delivery Note items are against, once each.

	The order is the order of the Delivery Notes, then of their items. It comes from the items, so it also
	works for a Delivery Note that was not saved since `custom_sales_orders` was added to it.
	"""
	if not delivery_notes:
		return []

	rows = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": ["in", delivery_notes], "against_sales_order": ["is", "set"]},
		fields=["parent", "against_sales_order"],
		order_by="idx asc",
	)
	position = {name: index for index, name in enumerate(delivery_notes)}
	rows.sort(key=lambda row: position[row.parent])

	return list(dict.fromkeys(row.against_sales_order for row in rows))


def get_order_details(sales_order: str | None) -> dict:
	"""The Customer PO and the Marketplace Order ID of a Sales Order. Empty without one."""
	details = {"customer_po": None, "marketplace_order_id": None}
	if not sales_order:
		return details

	fields = ["po_no"]
	has_marketplace = frappe.get_meta("Sales Order").has_field("marketplace_order_id")
	if has_marketplace:
		fields.append("marketplace_order_id")

	values = frappe.db.get_value("Sales Order", sales_order, fields, as_dict=True)
	if values:
		details["customer_po"] = values.po_no or None
		details["marketplace_order_id"] = (
			(values.get("marketplace_order_id") or None) if has_marketplace else None
		)
	return details
