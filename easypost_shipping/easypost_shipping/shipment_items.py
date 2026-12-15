# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The Items table of a Shipment: the items of its Delivery Notes, below the Delivery Note table.

ERPNext keeps one row for each Delivery Note in the Delivery Note table, and refuses the same note twice. So
the items are in a table of their own. The user does not edit it: the server fills it from the Delivery Notes
on each save of a draft, and the form fills it when a Delivery Note row is added or removed.
"""

from collections import defaultdict

import frappe
from frappe import _

ITEM_FIELDS = ["item_code", "item_name", "qty", "uom", "total_weight", "weight_uom"]


def set_items(doc, method=None):
	"""Shipment validate hook. A submitted Shipment keeps the rows that it has."""
	if doc.docstatus != 0:
		return

	doc.set("shipment_items", get_items(get_delivery_notes(doc)))


def get_delivery_notes(doc) -> list[str]:
	"""The Delivery Notes of the rows, once each, in the order of the rows."""
	return list(
		dict.fromkeys(row.delivery_note for row in doc.get("shipment_delivery_note") if row.delivery_note)
	)


@frappe.whitelist()
def get_form_items(delivery_notes: str | list) -> list[dict] | None:
	"""For the Shipment form. None when the user cannot read every Delivery Note.

	The form then leaves the table as it is, and the server fills it on save.
	"""
	delivery_notes = frappe.parse_json(delivery_notes) if isinstance(delivery_notes, str) else delivery_notes
	if not isinstance(delivery_notes, list) or not all(isinstance(name, str) for name in delivery_notes):
		frappe.throw(_("Delivery Notes must be a list of names."))

	if not all(frappe.has_permission("Delivery Note", "read", name) for name in delivery_notes):
		return None

	return get_items(list(dict.fromkeys(delivery_notes)))


def get_items(delivery_notes: list[str]) -> list[dict]:
	"""A row for each item of each Delivery Note, in the order of the notes, then of their items."""
	if not delivery_notes:
		return []

	by_note = defaultdict(list)
	for item in frappe.get_all(
		"Delivery Note Item",
		filters={"parent": ["in", delivery_notes], "parenttype": "Delivery Note"},
		fields=["parent", *ITEM_FIELDS],
		order_by="idx asc",
	):
		by_note[item.parent].append(
			{"delivery_note": item.parent, **{field: item[field] for field in ITEM_FIELDS}}
		)

	return [row for note in delivery_notes for row in by_note[note]]
