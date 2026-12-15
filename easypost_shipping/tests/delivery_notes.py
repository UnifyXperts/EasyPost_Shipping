"""Draft Delivery Notes and Packing Slips for tests. They use the test company and its warehouse."""

import frappe

COMPANY = "_Test EasyPost Company"
WAREHOUSE = "Finished Goods - TEC"
ITEM = "_Test EP Item"
CUSTOMER = "_Test EP Customer"


def make_item(weight_per_unit: float = 2, weight_uom: str | None = "Pound") -> str:
	if not frappe.db.exists("Item", ITEM):
		frappe.get_doc(
			doctype="Item",
			item_code=ITEM,
			item_name=ITEM,
			item_group="Consumable",
			stock_uom="Nos",
			is_stock_item=1,
		).insert()
	frappe.db.set_value("Item", ITEM, {"weight_per_unit": weight_per_unit, "weight_uom": weight_uom})
	# The Delivery Note reads the item from the cache, which set_value does not clear.
	frappe.clear_document_cache("Item", ITEM)
	return ITEM


def make_customer() -> str:
	if not frappe.db.exists("Customer", {"customer_name": CUSTOMER}):
		frappe.get_doc(
			doctype="Customer",
			customer_name=CUSTOMER,
			customer_group="Commercial",
			territory="Rest Of The World",
		).insert()
	return frappe.db.get_value("Customer", {"customer_name": CUSTOMER})


def make_delivery_note(qty: float = 3, shipping_service: str | None = None):
	"""A draft Delivery Note. A Packing Slip needs the note in draft."""
	return frappe.get_doc(
		doctype="Delivery Note",
		company=COMPANY,
		customer=make_customer(),
		set_warehouse=WAREHOUSE,
		shipping_service=shipping_service,
		# Keep a weight that the test set with make_item. Otherwise use the default weight.
		items=[
			{
				"item_code": ITEM if frappe.db.exists("Item", ITEM) else make_item(),
				"qty": qty,
				"rate": 10,
				"warehouse": WAREHOUSE,
			}
		],
	).insert()


def mark_submitted(note):
	"""Mark a draft Delivery Note as submitted, without stock or accounting entries.

	A Shipment takes only submitted Delivery Notes. The tests that need one do not need its ledger.
	"""
	frappe.db.set_value("Delivery Note", note.name, "docstatus", 1)
	for row in note.items:
		frappe.db.set_value("Delivery Note Item", row.name, "docstatus", 1)
	return note


def make_packing_slip(delivery_note, gross_weight: float = 0, net_weight_uom: str = "Pound"):
	slip = frappe.get_doc(
		doctype="Packing Slip",
		delivery_note=delivery_note.name,
		from_case_no=1,
		to_case_no=1,
		gross_weight_pkg=gross_weight,
		gross_weight_uom="Pound" if gross_weight else None,
		net_weight_uom=net_weight_uom,
		items=[
			{
				"item_code": row.item_code,
				"qty": row.qty,
				"dn_detail": row.name,
				"net_weight": row.weight_per_unit,
				"weight_uom": row.weight_uom,
			}
			for row in delivery_note.items
		],
	).insert()
	slip.submit()
	return slip
