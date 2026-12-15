from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.patches import (
	add_home_delivery_to_fedex_ground,
	complete_delivered_shipments,
	link_shipment_sales_order,
	update_tracking_statuses,
)
from easypost_shipping.tests.delivery_notes import make_delivery_note
from easypost_shipping.tests.test_sales_orders import make_note, make_sales_order


class TestPatches(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_patches_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_patches_test")

	def test_old_statuses_become_easypost_statuses(self):
		in_progress = insert_shipment(shipment_id="order_1", tracking_status="In Progress")
		returned = insert_shipment(shipment_id="order_2", tracking_status="Returned")
		lost = insert_shipment(shipment_id="order_3", tracking_status="Lost")
		delivered = insert_shipment(shipment_id="order_4", tracking_status="Delivered")

		update_tracking_statuses.execute()

		self.assertEqual(get_status(in_progress), "In Transit")
		self.assertEqual(get_status(returned), "Return to Sender")
		self.assertEqual(get_status(lost), "Failure")
		self.assertEqual(get_status(delivered), "Delivered")

	def test_fedex_ground_gets_the_home_delivery_alias_once(self):
		service = "_Test EP FedEx Patch - FEDEX_GROUND"
		if not frappe.db.exists("Parcel Service", "_Test EP FedEx Patch"):
			frappe.get_doc(doctype="Parcel Service", parcel_service_name="_Test EP FedEx Patch").insert()
		frappe.get_doc(
			doctype="Parcel Service Type",
			parcel_service="_Test EP FedEx Patch",
			parcel_service_type="FEDEX_GROUND",
		).insert()

		add_home_delivery_to_fedex_ground.execute()
		add_home_delivery_to_fedex_ground.execute()

		codes = frappe.get_doc("Parcel Service Type", service).get_service_codes()
		self.assertEqual(codes, ["FEDEX_GROUND", "GROUND_HOME_DELIVERY"])

	def test_delivery_notes_get_the_same_statuses(self):
		note = make_delivery_note()
		frappe.db.set_value("Delivery Note", note.name, "tracking_status", "In Progress")

		update_tracking_statuses.execute()

		self.assertEqual(frappe.db.get_value("Delivery Note", note.name, "tracking_status"), "In Transit")

	def test_a_shipment_without_a_label_loses_its_status(self):
		shipment = insert_shipment(tracking_status="Delivered", tracking_status_info="arrived_at_destination")

		update_tracking_statuses.execute()

		self.assertFalse(get_status(shipment))
		self.assertFalse(frappe.db.get_value("Shipment", shipment, "tracking_status_info"))

	def test_the_status_patch_can_run_twice(self):
		shipment = insert_shipment(shipment_id="order_1", tracking_status="In Progress")

		update_tracking_statuses.execute()
		update_tracking_statuses.execute()

		self.assertEqual(get_status(shipment), "In Transit")

	def test_delivered_shipments_are_completed(self):
		delivered = insert_shipment(shipment_id="order_1", tracking_status="Delivered")
		moving = insert_shipment(shipment_id="order_2", tracking_status="In Transit")
		cancelled = insert_shipment(shipment_id="order_3", tracking_status="Delivered", status="Cancelled")

		complete_delivered_shipments.execute()

		self.assertEqual(frappe.db.get_value("Shipment", delivered, "status"), "Completed")
		self.assertEqual(frappe.db.get_value("Shipment", moving, "status"), "Booked")
		self.assertEqual(frappe.db.get_value("Shipment", cancelled, "status"), "Cancelled")

	def test_shipments_are_linked_to_the_sales_order_of_their_notes(self):
		first, second = make_note("SO-A", "SO-B"), make_note("SO-B", "SO-C")
		shipment = insert_shipment(delivery_notes=[first.name, second.name])
		empty = insert_shipment()
		kept = insert_shipment(delivery_notes=[first.name], custom_sales_order="SO-X")

		with patch.object(link_shipment_sales_order, "sync_customizations") as sync:
			link_shipment_sales_order.execute()
			link_shipment_sales_order.execute()

		sync.assert_called_with("easypost_shipping")
		self.assertEqual(frappe.db.get_value("Shipment", shipment, "custom_sales_order"), "SO-A")
		self.assertFalse(frappe.db.get_value("Shipment", empty, "custom_sales_order"))
		self.assertEqual(
			frappe.db.get_value("Shipment", kept, "custom_sales_order"), "SO-X"
		)  # linked by hand

	def test_the_customer_po_and_the_marketplace_id_come_with_the_link(self):
		order = make_sales_order("PO-77")
		note = make_note(order.name)
		shipment = insert_shipment(delivery_notes=[note.name])

		with patch.object(link_shipment_sales_order, "sync_customizations"):
			link_shipment_sales_order.execute()

		values = frappe.db.get_value(
			"Shipment", shipment, ["custom_sales_order", "custom_customer_po"], as_dict=True
		)
		self.assertEqual((values.custom_sales_order, values.custom_customer_po), (order.name, "PO-77"))


def insert_shipment(delivery_notes: list[str] | None = None, **values) -> str:
	"""A Shipment saved without checks, with the values given. The patches read only these."""
	shipment = frappe.new_doc("Shipment")
	shipment.update({"docstatus": 1, "status": "Booked", **values})
	for name in delivery_notes or []:
		shipment.append("shipment_delivery_note", {"delivery_note": name})

	shipment.set_new_name()
	shipment.set_parent_in_children()
	shipment.db_insert()
	for row in shipment.shipment_delivery_note:
		row.db_insert()
	return shipment.name


def get_status(shipment: str) -> str | None:
	return frappe.db.get_value("Shipment", shipment, "tracking_status")
