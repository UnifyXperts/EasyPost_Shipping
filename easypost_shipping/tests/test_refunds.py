from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from easypost_shipping.easypost_shipping import payloads, refunds
from easypost_shipping.easypost_shipping.refunds import refund_label, update_refund_statuses
from easypost_shipping.tests.test_cancellations import CancelCase, make_booked_shipment, order_object
from easypost_shipping.tests.test_shipping import make_shipment, patch_transaction
from easypost_shipping.tests.utils import mock_response, patch_easypost

NO_ACCESS_USER = "easypost-refund-no-access@example.com"


def make_cancelled_shipment(shipment_id: str = "order_test_1"):
	"""A booked Shipment that was cancelled. The cancel check is skipped: the test is about the refund."""
	shipment = make_booked_shipment(shipment_id)
	shipment.db_set("docstatus", 2)
	shipment.reload()
	return shipment


class TestRefundLabel(CancelCase):
	"""Refund Label asks EasyPost to refund each parcel of a cancelled Shipment, and saves the answer."""

	def refund(self, shipment, *responses):
		with patch_easypost(*responses) as request:
			return refund_label(shipment.name), request

	def test_each_parcel_of_an_order_is_refunded(self):
		shipment = make_cancelled_shipment()

		status, request = self.refund(
			shipment,
			mock_response(200, order_object("pre_transit")),
			mock_response(200, {"id": "shp_a", "refund_status": "submitted"}),
			mock_response(200, {"id": "shp_b", "refund_status": "submitted"}),
		)

		self.assertEqual(status, "Submitted")
		self.assertEqual(
			[call.args[:2] for call in request.call_args_list],
			[
				("GET", "https://api.easypost.com/v2/orders/order_test_1"),
				("POST", "https://api.easypost.com/v2/shipments/shp_a/refund"),
				("POST", "https://api.easypost.com/v2/shipments/shp_b/refund"),
			],
		)
		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "refund_status"), "Submitted")

	def test_the_refund_is_written_as_a_comment(self):
		shipment = make_cancelled_shipment("shp_single")
		single = {"id": "shp_single", "tracker": {"status": "pre_transit"}}

		self.refund(
			shipment,
			mock_response(200, single),
			mock_response(200, {"id": "shp_single", "refund_status": "submitted"}),
		)

		comment = frappe.get_last_doc("Comment", {"reference_name": shipment.name, "comment_type": "Comment"})
		self.assertIn("asked EasyPost to refund the label", comment.content)

	def test_a_refused_refund_is_saved(self):
		shipment = make_cancelled_shipment()

		status, _request = self.refund(
			shipment,
			mock_response(200, order_object("pre_transit")),
			mock_response(200, {"id": "shp_a", "refund_status": "refunded"}),
			mock_response(200, {"id": "shp_b", "refund_status": "rejected"}),
		)

		self.assertEqual(status, "Rejected")

	def test_a_shipment_that_is_not_cancelled_is_refused(self):
		shipment = make_booked_shipment()

		with patch_easypost(mock_response(200)) as request:
			self.assertRaisesRegex(frappe.ValidationError, "Cancel Shipment", refund_label, shipment.name)

		request.assert_not_called()

	def test_a_label_made_elsewhere_is_refused(self):
		shipment = make_cancelled_shipment("trk_test_1")

		with patch_easypost(mock_response(200)) as request:
			self.assertRaisesRegex(
				frappe.ValidationError, "no label that EasyPost sold", refund_label, shipment.name
			)

		request.assert_not_called()

	def test_a_second_refund_is_refused(self):
		for status in ("Submitted", "Refunded"):
			shipment = make_cancelled_shipment()
			shipment.db_set("refund_status", status)

			with patch_easypost(mock_response(200)) as request:
				with self.assertRaisesRegex(frappe.ValidationError, "already asked for", msg=status):
					refund_label(shipment.name)
			request.assert_not_called()

	def test_a_label_that_another_shipment_uses_is_refused(self):
		shipment = make_cancelled_shipment()
		other = make_booked_shipment()  # a submitted Shipment with the same label

		with patch_easypost(mock_response(200)) as request:
			self.assertRaisesRegex(
				frappe.ValidationError, "Another Shipment uses this label", refund_label, shipment.name
			)

		request.assert_not_called()
		self.assertEqual(other.docstatus, 1)

	def test_a_label_in_use_is_refused(self):
		shipment = make_cancelled_shipment()

		with patch_easypost(mock_response(200, order_object("in_transit"))) as request:
			self.assertRaisesRegex(
				frappe.ValidationError, "cannot refund a label that is in use", refund_label, shipment.name
			)

		self.assertEqual(request.call_count, 1)  # the read, and no refund
		self.assertFalse(frappe.db.get_value("Shipment", shipment.name, "refund_status"))

	def test_an_error_from_easypost_changes_nothing(self):
		shipment = make_cancelled_shipment()

		with patch_easypost(
			mock_response(200, order_object("pre_transit")),
			mock_response(422, {"error": {"message": "Too late"}}),
		):
			self.assertRaises(frappe.ValidationError, refund_label, shipment.name)

		self.assertFalse(frappe.db.get_value("Shipment", shipment.name, "refund_status"))

	def test_a_label_that_the_customer_paid_for_gets_a_warning(self):
		shipment = make_cancelled_shipment()
		shipment.db_set("label_billed_to", "Customer account: FedEx ending 6789")

		with patch("frappe.msgprint") as msgprint:
			self.refund(
				shipment,
				mock_response(200, order_object("pre_transit")),
				mock_response(200, {"id": "shp_a", "refund_status": "submitted"}),
				mock_response(200, {"id": "shp_b", "refund_status": "submitted"}),
			)

		self.assertIn("customer's account paid", msgprint.call_args.args[0])

	def test_a_user_who_cannot_cancel_the_shipment_is_refused(self):
		shipment = make_cancelled_shipment()
		if not frappe.db.exists("User", NO_ACCESS_USER):
			frappe.get_doc(
				doctype="User", email=NO_ACCESS_USER, first_name="No Access", send_welcome_email=0
			).insert()
		frappe.set_user(NO_ACCESS_USER)

		with patch_easypost(mock_response(200)) as request:
			self.assertRaises(frappe.PermissionError, refund_label, shipment.name)

		request.assert_not_called()


class TestUpdateRefundStatuses(CancelCase):
	"""The daily job follows the refunds that EasyPost has not decided yet."""

	def make_submitted_refund(self, **values):
		shipment = make_cancelled_shipment()
		shipment.db_set({"refund_status": "Submitted", **values})
		return shipment

	def test_a_decided_refund_is_saved(self):
		shipment = self.make_submitted_refund()

		with (
			patch_transaction(),
			patch_easypost(mock_response(200, order_object("pre_transit", refund_status="refunded"))),
		):
			update_refund_statuses()

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "refund_status"), "Refunded")

	def test_a_refund_that_is_still_open_stays_submitted(self):
		shipment = self.make_submitted_refund()

		with (
			patch_transaction(),
			patch_easypost(mock_response(200, order_object("pre_transit", refund_status="submitted"))),
		):
			update_refund_statuses()

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "refund_status"), "Submitted")

	def test_the_job_continues_after_a_failure(self):
		failing, working = self.make_submitted_refund(), self.make_submitted_refund()

		def read(self, easypost_id):
			if self.shipment == failing.name:
				raise frappe.ValidationError
			return order_object("pre_transit", refund_status="refunded")

		with (
			patch_transaction(),
			patch("easypost_shipping.easypost_shipping.easypost_client.EasyPostClient.read", read),
			patch("frappe.log_error") as log_error,
		):
			update_refund_statuses()

		self.assertEqual(frappe.db.get_value("Shipment", working.name, "refund_status"), "Refunded")
		self.assertEqual(frappe.db.get_value("Shipment", failing.name, "refund_status"), "Submitted")
		log_error.assert_called_once()

	def test_shipments_that_are_not_cancelled_or_not_submitted_are_left_alone(self):
		active = make_booked_shipment()
		active.db_set("refund_status", "Submitted")
		done = make_cancelled_shipment()
		done.db_set("refund_status", "Refunded")

		with patch_transaction(), patch_easypost(mock_response(200)) as request:
			update_refund_statuses()

		request.assert_not_called()

	def test_nothing_is_asked_while_easypost_is_off(self):
		self.make_submitted_refund()
		frappe.db.set_single_value("EasyPost Settings", "enabled", 0)
		frappe.clear_document_cache("EasyPost Settings", "EasyPost Settings")

		with patch_transaction(), patch_easypost(mock_response(200)) as request:
			update_refund_statuses()

		request.assert_not_called()


class TestCombineRefundStatuses(UnitTestCase):
	def test_a_refund_that_was_refused_or_is_open_comes_first(self):
		self.assertEqual(payloads.combine_refund_statuses(["refunded", "rejected"]), "Rejected")
		self.assertEqual(payloads.combine_refund_statuses(["refunded", "submitted"]), "Submitted")
		self.assertEqual(payloads.combine_refund_statuses(["rejected", "submitted"]), "Rejected")

	def test_refunded_only_when_every_parcel_is_refunded(self):
		self.assertEqual(payloads.combine_refund_statuses(["refunded", "refunded"]), "Refunded")

	def test_no_answer_or_not_applicable_is_not_applicable(self):
		self.assertEqual(payloads.combine_refund_statuses([None]), "Not Applicable")
		self.assertEqual(payloads.combine_refund_statuses(["not_applicable"]), "Not Applicable")
		self.assertEqual(payloads.combine_refund_statuses([]), "Not Applicable")

	def test_the_statuses_of_an_order_are_read_for_each_parcel(self):
		order = order_object("pre_transit", refund_status="submitted")

		self.assertEqual(payloads.get_refund_statuses(order), ["submitted", "submitted"])
