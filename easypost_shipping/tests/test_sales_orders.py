import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from easypost_shipping.easypost_shipping.sales_orders import (
	get_order_details,
	get_sales_order_details,
	get_sales_orders,
	set_sales_order,
)
from easypost_shipping.tests.delivery_notes import (
	COMPANY,
	ITEM,
	WAREHOUSE,
	make_customer,
	make_delivery_note,
	make_item,
	mark_submitted,
)
from easypost_shipping.tests.test_shipping import make_shipment

NO_ACCESS_USER = "easypost-so-no-access@example.com"


class TestShipmentSalesOrder(IntegrationTestCase):
	"""The Sales Order of a Shipment comes from the Delivery Notes it holds."""

	def setUp(self):
		frappe.clear_messages()
		frappe.db.savepoint("easypost_shipment_sales_order_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_shipment_sales_order_test")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_each_sales_order_is_listed_once_in_the_order_of_the_notes(self):
		first = make_note("SO-B", "SO-A")
		second = make_note("SO-A", "SO-C")

		self.assertEqual(get_sales_orders([first.name, second.name]), ["SO-B", "SO-A", "SO-C"])
		self.assertEqual(get_sales_orders([second.name, first.name]), ["SO-A", "SO-C", "SO-B"])

	def test_items_without_a_sales_order_add_nothing(self):
		note = make_note(None)

		self.assertEqual(get_sales_orders([note.name]), [])
		self.assertEqual(get_sales_orders([]), [])

	def test_saving_a_shipment_links_the_first_sales_order_and_follows_the_notes(self):
		order_a, order_b, order_c = (make_sales_order(f"PO-{n}") for n in "ABC")
		first, second = make_note(order_a.name, order_b.name), make_note(order_c.name)
		shipment = make_shipment(submit=False)
		self.assertFalse(shipment.custom_sales_order)

		shipment.set(
			"shipment_delivery_note", [{"delivery_note": first.name}, {"delivery_note": second.name}]
		)
		shipment.save()
		self.assertEqual(shipment.custom_sales_order, order_a.name)
		self.assertIn("more than one Sales Order", str(frappe.message_log[-1]))
		frappe.clear_messages()

		shipment.set("shipment_delivery_note", [{"delivery_note": second.name}])
		shipment.save()
		self.assertEqual((shipment.custom_sales_order, shipment.custom_customer_po), (order_c.name, "PO-C"))
		self.assertEqual(frappe.message_log, [])

	def test_a_shipment_without_notes_keeps_the_sales_order_that_was_selected(self):
		order = make_sales_order("PO-5")
		shipment = make_shipment(submit=False)
		shipment.set("shipment_delivery_note", [])
		shipment.custom_sales_order = order.name

		set_sales_order(shipment)

		self.assertEqual((shipment.custom_sales_order, shipment.custom_customer_po), (order.name, "PO-5"))

	def test_the_customer_po_and_the_marketplace_id_follow_the_sales_order(self):
		order = make_sales_order("PO-9", marketplace_order_id="#1001")
		note = make_note(order.name)
		shipment = make_shipment(submit=False)

		shipment.set("shipment_delivery_note", [{"delivery_note": note.name}])
		shipment.save()

		self.assertEqual((shipment.custom_sales_order, shipment.custom_customer_po), (order.name, "PO-9"))
		if frappe.get_meta("Sales Order").has_field("marketplace_order_id"):
			self.assertEqual(shipment.custom_marketplace_order_id, "#1001")
		else:
			self.assertFalse(shipment.custom_marketplace_order_id)

		shipment.set("shipment_delivery_note", [])
		shipment.custom_sales_order = None
		shipment.save()
		self.assertEqual((shipment.custom_customer_po, shipment.custom_marketplace_order_id), (None, None))

	def test_a_new_shipment_gets_the_sales_order_when_it_is_inserted(self):
		order = make_sales_order("PO-N")
		note = make_note(order.name)
		shipment = make_shipment(submit=False)
		new = frappe.copy_doc(shipment)
		new.set("shipment_delivery_note", [{"delivery_note": note.name}])
		new.insert()

		self.assertEqual((new.custom_sales_order, new.custom_customer_po), (order.name, "PO-N"))

	def test_the_details_of_a_sales_order_that_is_not_there_are_empty(self):
		self.assertEqual(
			get_order_details("SO-NOT-THERE"), {"customer_po": None, "marketplace_order_id": None}
		)
		self.assertEqual(get_order_details(None), {"customer_po": None, "marketplace_order_id": None})

	def test_only_the_marketplace_order_id_is_read_only(self):
		meta = frappe.get_meta("Shipment")
		self.assertEqual(meta.get_field("custom_marketplace_order_id").read_only, 1)
		self.assertEqual(meta.get_field("custom_customer_po").read_only, 0)
		link = meta.get_field("custom_sales_order")
		self.assertEqual((link.options, link.read_only, link.read_only_depends_on), ("Sales Order", 0, None))
		for fieldname in ("custom_sales_order", "custom_customer_po", "custom_marketplace_order_id"):
			self.assertEqual(meta.get_field(fieldname).in_list_view, 1, fieldname)
		self.assertFalse(meta.has_field("custom_sales_order_references"))

	def saved(self, shipment):
		"""The Shipment as Frappe has it while it validates a save: with its values from the database."""
		shipment._doc_before_save = frappe.get_doc("Shipment", shipment.name)
		return shipment

	def test_a_sales_order_that_the_user_selected_stays_until_the_delivery_notes_change(self):
		order_a, order_b = make_sales_order("PO-A"), make_sales_order("PO-B")
		note_a, note_b = make_note(order_a.name), make_note(order_b.name)
		shipment = make_shipment(submit=False)
		shipment.set("shipment_delivery_note", [{"delivery_note": note_a.name}])
		shipment.save()
		self.assertEqual(shipment.custom_sales_order, order_a.name)

		shipment.custom_sales_order = order_b.name  # selected by the user
		shipment.save()
		self.assertEqual((shipment.custom_sales_order, shipment.custom_customer_po), (order_b.name, "PO-B"))

		shipment.set(
			"shipment_delivery_note", [{"delivery_note": note_a.name}, {"delivery_note": note_b.name}]
		)
		shipment.save()
		self.assertEqual((shipment.custom_sales_order, shipment.custom_customer_po), (order_a.name, "PO-A"))

	def test_a_customer_po_that_the_user_typed_stays_until_the_sales_order_changes(self):
		order_a, order_b = make_sales_order("PO-A"), make_sales_order("PO-B")
		note = make_note(order_a.name)
		shipment = make_shipment(submit=False)
		shipment.set("shipment_delivery_note", [{"delivery_note": note.name}])
		shipment.save()

		shipment.custom_customer_po = "PO typed by hand"
		shipment.save()
		self.assertEqual(shipment.custom_customer_po, "PO typed by hand")

		shipment.custom_sales_order = order_b.name
		shipment.save()
		self.assertEqual(shipment.custom_customer_po, "PO-B")

		shipment.custom_customer_po = None  # cleared: it comes from the Sales Order again
		shipment.save()
		self.assertEqual(shipment.custom_customer_po, "PO-B")

	def test_the_form_call_takes_a_json_list(self):
		order = make_sales_order("PO-1")
		note = make_note(order.name)

		details = get_sales_order_details(frappe.as_json([note.name]))

		self.assertEqual((details["sales_order"], details["customer_po"]), (order.name, "PO-1"))
		self.assertEqual(details["sales_orders"], [order.name])
		self.assertEqual(get_sales_order_details([])["sales_order"], None)

	def test_the_form_call_refuses_input_that_is_not_a_list_of_names(self):
		for bad in ('{"parent": ["!=", ""]}', "[1]", '[["x"]]', "7"):
			with self.assertRaises(frappe.ValidationError, msg=bad):
				get_sales_order_details(bad)

	def test_the_form_call_gives_nothing_when_a_note_cannot_be_read(self):
		note = make_note("SO-A")
		if not frappe.db.exists("User", NO_ACCESS_USER):
			frappe.get_doc(doctype="User", email=NO_ACCESS_USER, first_name="No Access").insert()
		frappe.set_user(NO_ACCESS_USER)

		self.assertIsNone(get_sales_order_details([note.name]))


def make_sales_order(customer_po: str, **values):
	"""A draft Sales Order with a Customer PO. Marketplace values are set only on a site that has the field."""
	make_item(weight_per_unit=2, weight_uom="Pound")
	order = frappe.get_doc(
		doctype="Sales Order",
		company=COMPANY,
		customer=make_customer(),
		transaction_date=today(),
		delivery_date=add_days(today(), 3),
		po_no=customer_po,
		items=[{"item_code": ITEM, "qty": 1, "rate": 10, "warehouse": WAREHOUSE}],
	).insert()
	if frappe.get_meta("Sales Order").has_field("marketplace_order_id"):
		# set_value skips the link check: the test makes no Marketplace Order ID record
		frappe.db.set_value(
			"Sales Order", order.name, "marketplace_order_id", values.get("marketplace_order_id")
		)
	return order


def make_note(*sales_orders: str | None):
	"""A Delivery Note marked as submitted, with one item for each argument, against that Sales Order.

	Plain names keep the test off real Sales Orders: set_value skips the link check.
	"""
	note = make_delivery_note()
	for _row in sales_orders[1:]:
		note.append("items", {"item_code": ITEM, "qty": 1, "rate": 10, "warehouse": WAREHOUSE})
	note.save()
	for row, sales_order in zip(note.items, sales_orders, strict=True):
		frappe.db.set_value("Delivery Note Item", row.name, "against_sales_order", sales_order)
	return mark_submitted(note)
