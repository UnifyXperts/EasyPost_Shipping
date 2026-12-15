import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from easypost_shipping.easypost_shipping import shipping
from easypost_shipping.easypost_shipping.easypost_client import get_endpoint
from easypost_shipping.easypost_shipping.outside_labels import record_outside_label
from easypost_shipping.easypost_shipping.payloads import (
	get_shipments,
	get_tracker_booking,
	get_tracking_data,
)
from easypost_shipping.tests.delivery_notes import make_delivery_note
from easypost_shipping.tests.test_shipping import make_service_type, make_shipment
from easypost_shipping.tests.utils import mock_response, patch_easypost

NO_ACCESS_USER = "easypost-outside-label-no-access@example.com"
TRACKER = {
	"id": "trk_test_1",
	"tracking_code": "794892128928",
	"carrier": "FedEx",
	"status": "in_transit",
	"status_detail": "arrived_at_facility",
	"public_url": "https://track.test/trk_test_1",
}


class TestOutsideLabels(IntegrationTestCase):
	"""A label made on the carrier site, with the customer's account, is booked with its tracking number."""

	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		super().setUpClass()

	def setUp(self):
		frappe.db.savepoint("easypost_outside_labels_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_outside_labels_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		self.addCleanup(frappe.set_user, "Administrator")

		with patch_easypost(mock_response(200)):
			settings = frappe.get_single("EasyPost Settings")
			settings.update(
				{
					"enabled": 1,
					"use_test_environment": 1,
					"test_api_key": "EZTK_test",
					"parcel_weight_uom": "Kg",
					"parcel_length_uom": "Centimeter",
				}
			)
			settings.save()
		make_service_type("FedEx", "FEDEX_GROUND")
		self.shipment = make_shipment()

	def book(self, carrier: str = "FedEx", number: str = "7948 9212 8928", tracker: dict | None = None):
		with patch_easypost(mock_response(200, tracker or TRACKER)) as request:
			result = record_outside_label(self.shipment.name, carrier, number)
		self.shipment.reload()
		return result, request

	def test_the_shipment_is_booked_with_the_tracking_of_the_label(self):
		result, request = self.book()

		self.assertEqual(request.call_args.args[:2], ("POST", "https://api.easypost.com/v2/trackers"))
		self.assertEqual(
			request.call_args.kwargs["json"],
			{"tracker": {"tracking_code": "794892128928", "carrier": "FedEx"}},
		)
		self.assertEqual(result["shipment_id"], "trk_test_1")
		self.assertEqual(
			(
				self.shipment.service_provider,
				self.shipment.shipment_id,
				self.shipment.carrier,
				self.shipment.awb_number,
				self.shipment.tracking_url,
				self.shipment.status,
				self.shipment.tracking_status,
				self.shipment.tracking_status_info,
			),
			(
				"EasyPost",
				"trk_test_1",
				"FedEx",
				"794892128928",
				"https://track.test/trk_test_1",
				"Booked",
				"In Transit",
				"arrived_at_facility",
			),
		)
		self.assertIn("outside ERPNext", self.shipment.label_billed_to)

	def test_a_delivered_parcel_completes_the_shipment(self):
		self.book(tracker={**TRACKER, "status": "delivered"})

		self.assertEqual((self.shipment.status, self.shipment.tracking_status), ("Completed", "Delivered"))

	def test_the_delivery_notes_get_the_carrier_and_the_tracking(self):
		note = make_delivery_note()
		frappe.get_doc(
			doctype="Shipment Delivery Note",
			parent=self.shipment.name,
			parenttype="Shipment",
			parentfield="shipment_delivery_note",
			delivery_note=note.name,
			idx=1,
		).db_insert()

		self.book()

		values = frappe.db.get_value(
			"Delivery Note",
			note.name,
			["parcel_service", "tracking_number", "tracking_status", "delivery_type"],
			as_dict=True,
		)
		self.assertEqual(
			values,
			{
				"parcel_service": "FedEx",
				"tracking_number": "794892128928",
				"tracking_status": "In Transit",
				"delivery_type": "Parcel Service",
			},
		)

	def test_a_carrier_that_the_tracker_api_does_not_name_is_left_for_easypost_to_find(self):
		frappe.get_doc(doctype="Parcel Service", parcel_service_name="Acme Freight").insert()

		_result, request = self.book(carrier="Acme Freight", tracker={**TRACKER, "carrier": "AcmeFreight"})

		self.assertEqual(request.call_args.kwargs["json"], {"tracker": {"tracking_code": "794892128928"}})
		self.assertEqual(self.shipment.carrier, "AcmeFreight")

	def test_the_tracking_updates_like_any_other_booking(self):
		self.book()

		with patch_easypost(mock_response(200, {**TRACKER, "status": "delivered"})) as request:
			shipping.update_tracking(self.shipment.name)

		self.assertEqual(
			request.call_args.args[:2], ("GET", "https://api.easypost.com/v2/trackers/trk_test_1")
		)
		self.shipment.reload()
		self.assertEqual((self.shipment.status, self.shipment.tracking_status), ("Completed", "Delivered"))

	def test_a_tracking_number_that_is_not_valid_is_refused(self):
		for number in ("", "123", "<b>7948921289</b>", "1" * 41):
			with patch_easypost(mock_response(200, TRACKER)) as request:
				with self.assertRaises(frappe.ValidationError, msg=number):
					record_outside_label(self.shipment.name, "FedEx", number)
			request.assert_not_called()

	def test_a_carrier_that_is_not_a_parcel_service_is_refused(self):
		with patch_easypost(mock_response(200, TRACKER)) as request:
			self.assertRaises(
				frappe.ValidationError, record_outside_label, self.shipment.name, "No Such", "794892128928"
			)

		request.assert_not_called()

	def test_a_booked_shipment_cannot_be_booked_again(self):
		self.book()

		with patch_easypost(mock_response(200, TRACKER)) as request:
			self.assertRaisesRegex(
				frappe.ValidationError,
				"already booked",
				record_outside_label,
				self.shipment.name,
				"FedEx",
				"794892128928",
			)

		request.assert_not_called()

	def test_a_draft_shipment_cannot_be_booked(self):
		draft = make_shipment(submit=False)

		with patch_easypost(mock_response(200, TRACKER)) as request:
			self.assertRaises(
				frappe.ValidationError, record_outside_label, draft.name, "FedEx", "794892128928"
			)

		request.assert_not_called()

	def test_a_user_who_cannot_write_the_shipment_is_refused(self):
		if not frappe.db.exists("User", NO_ACCESS_USER):
			frappe.get_doc(doctype="User", email=NO_ACCESS_USER, first_name="No Access").insert()
		frappe.set_user(NO_ACCESS_USER)

		with patch_easypost(mock_response(200, TRACKER)) as request:
			self.assertRaises(
				frappe.PermissionError, record_outside_label, self.shipment.name, "FedEx", "794892128928"
			)

		request.assert_not_called()


class TestTrackerPayloads(UnitTestCase):
	def test_a_tracker_id_is_read_from_the_trackers_endpoint(self):
		self.assertEqual(get_endpoint("trk_1"), "trackers")
		self.assertEqual(get_endpoint("shp_1"), "shipments")
		self.assertEqual(get_endpoint("order_1"), "orders")

	def test_a_tracker_is_its_own_shipment(self):
		self.assertEqual(get_shipments(TRACKER)[0]["tracker"], TRACKER)

	def test_tracking_data_is_read_from_a_tracker(self):
		self.assertEqual(
			get_tracking_data(TRACKER),
			{
				"awb_number": "794892128928",
				"tracking_status": "In Transit",
				"tracking_status_info": "arrived_at_facility",
				"tracking_url": "https://track.test/trk_test_1",
			},
		)

	def test_the_booking_of_a_tracker_has_no_service_or_price(self):
		booking = get_tracker_booking(TRACKER, "FedEx")

		self.assertEqual(booking["shipment_id"], "trk_test_1")
		self.assertNotIn("carrier_service", booking)
		self.assertNotIn("shipment_amount", booking)
