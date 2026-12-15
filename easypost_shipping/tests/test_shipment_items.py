import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping.shipment_items import (
	ITEM_FIELDS,
	get_form_items,
	get_items,
	set_items,
)
from easypost_shipping.tests.delivery_notes import ITEM, WAREHOUSE, make_delivery_note


def make_note(*quantities: int):
	"""A draft Delivery Note with one item row for each quantity. An item costs 10 and weighs 2 pounds a unit."""
	note = make_delivery_note(qty=quantities[0])
	for qty in quantities[1:]:
		note.append("items", {"item_code": ITEM, "qty": qty, "rate": 10, "warehouse": WAREHOUSE})
	note.save()
	return note


def make_draft(*notes: str):
	"""A Shipment that is not saved, with a row for each Delivery Note."""
	shipment = frappe.new_doc("Shipment")
	for note in notes:
		shipment.append("shipment_delivery_note", {"delivery_note": note})
	return shipment


def table(shipment: str, doctype: str, fields: list[str]) -> list[tuple]:
	rows = frappe.get_all(doctype, filters={"parent": shipment}, fields=fields, order_by="idx asc")
	return [tuple(row[field] for field in fields) for row in rows]


class TestItemsTable(IntegrationTestCase):
	"""The Items table of a Shipment has a row for each item of its Delivery Notes."""

	def setUp(self):
		frappe.db.savepoint("easypost_shipment_items_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_shipment_items_test")

	def test_the_table_is_read_only_and_below_the_delivery_note_table(self):
		meta = frappe.get_meta("Shipment")
		names = [f.fieldname for f in meta.fields]

		self.assertEqual(names[names.index("shipment_delivery_note") + 1], "shipment_items")
		self.assertEqual(meta.get_field("shipment_items").read_only, 1)
		for field in frappe.get_meta("Shipment Item").fields:
			self.assertEqual(field.read_only, 1, field.fieldname)

	def test_the_item_fields_are_fields_of_the_delivery_note_item(self):
		source = frappe.get_meta("Delivery Note Item")
		for fieldname in ITEM_FIELDS:
			self.assertTrue(source.has_field(fieldname), fieldname)

	def test_the_hook_makes_a_row_for_each_item_of_each_note_in_order(self):
		first, second = make_note(3, 1), make_note(2)
		shipment = make_draft(second.name, first.name)

		set_items(shipment)

		self.assertEqual(
			[
				(r.delivery_note, r.item_code, r.qty, r.total_weight, r.weight_uom)
				for r in shipment.shipment_items
			],
			[
				(second.name, ITEM, 2, 4, "Pound"),
				(first.name, ITEM, 3, 6, "Pound"),
				(first.name, ITEM, 1, 2, "Pound"),
			],
		)

	def test_a_removed_note_removes_its_items(self):
		first, second = make_note(3), make_note(2)
		shipment = make_draft(first.name, second.name)
		set_items(shipment)

		shipment.set("shipment_delivery_note", shipment.shipment_delivery_note[:1])
		set_items(shipment)

		self.assertEqual([r.delivery_note for r in shipment.shipment_items], [first.name])

	def test_the_same_note_twice_gives_its_items_once(self):
		note = make_note(3, 1)
		shipment = make_draft(note.name, note.name)

		set_items(shipment)

		self.assertEqual([r.qty for r in shipment.shipment_items], [3, 1])

	def test_a_submitted_shipment_keeps_its_items(self):
		note = make_note(3)
		shipment = make_draft(note.name)
		shipment.docstatus = 1

		set_items(shipment)

		self.assertEqual(shipment.shipment_items, [])

	def test_a_note_that_is_not_there_gives_no_items(self):
		self.assertEqual(get_items(["MAT-DN-NOT-THERE"]), [])
		self.assertEqual(get_items([]), [])

	def test_the_form_gets_the_items_and_a_user_without_read_gets_nothing(self):
		note = make_note(3)

		self.assertEqual([i["qty"] for i in get_form_items([note.name])], [3])

		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertIsNone(get_form_items([note.name]))

	def test_the_form_refuses_a_list_that_is_not_names(self):
		with self.assertRaises(frappe.ValidationError):
			get_form_items([{"name": "x"}])
