from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping import cancellations
from easypost_shipping.tests.delivery_notes import make_delivery_note
from easypost_shipping.tests.test_shipping import get_order, make_shipment
from easypost_shipping.tests.utils import REQUESTS_TARGET, enable_easypost, mock_response, patch_easypost

SCANNED = ["in_transit", "out_for_delivery", "available_for_pickup", "delivered"]
NOT_SCANNED = ["pre_transit", "return_to_sender", "failure"]


def order_object(status: str, ids=("shp_a", "shp_b"), refund_status: str | None = None) -> dict:
	"""A bought Order with a parcel for each id, as EasyPost answers a read."""
	order = get_order("SHIPMENT-TEST", status)
	order["shipments"] = [
		{**shipment, "id": shipment_id, "refund_status": refund_status}
		for shipment, shipment_id in zip(order["shipments"], ids, strict=True)
	]
	return order


def make_booked_shipment(shipment_id: str = "order_test_1", awb_number: str = "TRK1, TRK2"):
	shipment = make_shipment()
	shipment.db_set(
		{
			"service_provider": "EasyPost",
			"shipment_id": shipment_id,
			"awb_number": awb_number,
			"carrier": "USPS",
			"status": "Booked",
		}
	)
	shipment.reload()
	return shipment


class CancelCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		super().setUpClass()

	def setUp(self):
		frappe.db.savepoint("easypost_cancel_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_cancel_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		enable_easypost()


class TestCancelCheck(CancelCase):
	"""Cancelling asks EasyPost where the parcel is, and refuses when the carrier has it."""

	def test_a_parcel_that_the_carrier_has_cannot_be_cancelled(self):
		for status in SCANNED:
			shipment = make_booked_shipment()
			with patch_easypost(mock_response(200, order_object(status))):
				with self.assertRaisesRegex(frappe.ValidationError, "carrier has this parcel", msg=status):
					shipment.cancel()
			self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "docstatus"), 1, status)

	def test_a_delivered_parcel_points_to_a_sales_return(self):
		shipment = make_booked_shipment()

		with patch_easypost(mock_response(200, order_object("delivered"))):
			self.assertRaisesRegex(frappe.ValidationError, "Sales Return", shipment.cancel)

	def test_a_parcel_in_transit_points_to_the_carrier(self):
		shipment = make_booked_shipment()

		with patch_easypost(mock_response(200, order_object("in_transit"))):
			self.assertRaisesRegex(frappe.ValidationError, "intercept", shipment.cancel)

	def test_a_parcel_that_the_carrier_does_not_have_can_be_cancelled(self):
		for status in NOT_SCANNED:
			shipment = make_booked_shipment()
			with patch_easypost(mock_response(200, order_object(status))):
				shipment.cancel()
			self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "docstatus"), 2, status)

	def test_a_label_without_a_tracker_can_be_cancelled(self):
		shipment = make_booked_shipment()

		with patch_easypost(mock_response(200, {"id": "order_test_1", "shipments": [{}]})):
			shipment.cancel()

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "docstatus"), 2)

	def test_a_label_that_easypost_does_not_know_can_be_cancelled(self):
		# A label of the test mode, or of another account, is a 404. The user must still be able to cancel.
		shipment = make_booked_shipment()

		with patch_easypost(mock_response(404, {"error": {"message": "Not found"}})):
			shipment.cancel()

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "docstatus"), 2)

	def test_the_cancel_waits_when_easypost_answers_with_an_error(self):
		shipment = make_booked_shipment()

		with patch_easypost(mock_response(500, {"error": {"message": "Down"}})):
			self.assertRaises(frappe.ValidationError, shipment.cancel)

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "docstatus"), 1)

	def test_the_cancel_waits_when_easypost_does_not_answer(self):
		shipment = make_booked_shipment()

		with patch(REQUESTS_TARGET, side_effect=requests.ConnectionError()):
			self.assertRaisesRegex(frappe.ValidationError, "did not answer", shipment.cancel)

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "docstatus"), 1)

	def test_a_shipment_without_a_label_is_cancelled_without_a_call(self):
		shipment = make_shipment()

		with patch_easypost(mock_response(200)) as request:
			shipment.cancel()

		request.assert_not_called()

	def test_a_shipment_of_another_provider_is_cancelled_without_a_call(self):
		shipment = make_booked_shipment()
		shipment.db_set("service_provider", "SendCloud")

		with patch_easypost(mock_response(200)) as request:
			shipment.cancel()

		request.assert_not_called()

	def test_nothing_is_asked_while_easypost_is_off(self):
		shipment = make_booked_shipment()
		frappe.db.set_single_value("EasyPost Settings", "enabled", 0)
		frappe.clear_document_cache("EasyPost Settings", "EasyPost Settings")

		with patch_easypost(mock_response(200)) as request:
			shipment.cancel()

		request.assert_not_called()

	def test_a_label_made_elsewhere_follows_the_same_rule(self):
		tracker = {
			"id": "trk_test_1",
			"tracking_code": "TRK1",
			"status": "in_transit",
			"public_url": "https://t.test",
		}
		shipment = make_booked_shipment("trk_test_1", "TRK1")

		with patch_easypost(mock_response(200, tracker)) as request:
			self.assertRaisesRegex(frappe.ValidationError, "carrier has this parcel", shipment.cancel)

		self.assertEqual(
			request.call_args.args[:2], ("GET", "https://api.easypost.com/v2/trackers/trk_test_1")
		)
		shipment.reload()
		with patch_easypost(mock_response(200, {**tracker, "status": "pre_transit"})):
			shipment.cancel()


class TestAfterTheCancel(CancelCase):
	def test_the_delivery_notes_lose_the_label_that_was_cancelled(self):
		note = make_delivery_note()
		values = {
			"tracking_number": "TRK1, TRK2",
			"parcel_service": "USPS",
			"delivery_type": "Parcel Service",
		}
		frappe.db.set_value("Delivery Note", note.name, dict(values))  # set_value adds keys to its argument
		shipment = make_booked_shipment()
		frappe.get_doc(
			doctype="Shipment Delivery Note",
			parent=shipment.name,
			parenttype="Shipment",
			parentfield="shipment_delivery_note",
			delivery_note=note.name,
			idx=1,
		).db_insert()
		shipment.reload()

		with patch_easypost(mock_response(200, order_object("pre_transit"))):
			shipment.cancel()

		self.assertEqual(
			frappe.db.get_value("Delivery Note", note.name, list(values), as_dict=True),
			dict.fromkeys(values),
		)

	def test_a_delivery_note_with_another_label_keeps_it(self):
		note = make_delivery_note()
		frappe.db.set_value(
			"Delivery Note", note.name, {"tracking_number": "OTHER9", "parcel_service": "UPS"}
		)
		shipment = make_booked_shipment()
		frappe.get_doc(
			doctype="Shipment Delivery Note",
			parent=shipment.name,
			parenttype="Shipment",
			parentfield="shipment_delivery_note",
			delivery_note=note.name,
			idx=1,
		).db_insert()
		shipment.reload()

		with patch_easypost(mock_response(200, order_object("pre_transit"))):
			shipment.cancel()

		self.assertEqual(frappe.db.get_value("Delivery Note", note.name, "tracking_number"), "OTHER9")

	def test_the_user_is_told_to_refund_the_label(self):
		shipment = make_booked_shipment()

		with patch("frappe.msgprint") as msgprint:
			cancellations.on_cancel(shipment)

		self.assertIn("Refund Label", msgprint.call_args_list[0].args[0])

	def test_the_user_is_told_to_cancel_a_label_made_elsewhere_on_the_carrier_site(self):
		shipment = make_booked_shipment("trk_test_1", "TRK1")

		with patch("frappe.msgprint") as msgprint:
			cancellations.on_cancel(shipment)

		self.assertIn("carrier site", msgprint.call_args_list[0].args[0])

	def test_the_user_is_warned_when_shopify_has_the_tracking(self):
		shipment = make_booked_shipment()
		shipment.shopify_fulfillments = "#1001: gid://shopify/Fulfillment/1"

		with patch("frappe.msgprint") as msgprint:
			cancellations.on_cancel(shipment)

		self.assertTrue(any("Shopify already has" in call.args[0] for call in msgprint.call_args_list))


class TestOldLabelWarning(CancelCase):
	def amended_from(self, **values):
		old = make_booked_shipment()
		old.db_set(values)
		old.db_set("docstatus", 2)
		shipment = frappe.new_doc("Shipment")
		shipment.amended_from = old.name
		return shipment

	def warn(self, shipment) -> bool:
		with patch("frappe.msgprint") as msgprint:
			cancellations.warn_about_old_label(shipment)
		return msgprint.called

	def test_an_amended_shipment_is_warned_about_the_label_that_was_not_refunded(self):
		self.assertTrue(self.warn(self.amended_from()))

	def test_no_warning_once_a_refund_was_asked_for(self):
		self.assertFalse(self.warn(self.amended_from(refund_status="Submitted")))

	def test_no_warning_for_a_label_made_elsewhere(self):
		self.assertFalse(self.warn(self.amended_from(shipment_id="trk_test_1")))

	def test_no_warning_for_a_shipment_that_is_not_an_amendment(self):
		self.assertFalse(self.warn(frappe.new_doc("Shipment")))
