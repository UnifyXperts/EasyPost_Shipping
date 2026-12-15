import frappe
from frappe.tests import UnitTestCase

from easypost_shipping.easypost_shipping.easypost_client import get_api_error_message
from easypost_shipping.easypost_shipping.payloads import (
	OUNCES_PER,
	filter_rates,
	get_booking,
	get_customs_info,
	get_customs_reason,
	get_easypost_address,
	get_parcel_list,
	get_shipments,
	get_status_info,
	get_tracking_status,
	is_military_address,
)
from easypost_shipping.easypost_shipping.tracking_statuses import (
	FINAL_STATUSES,
	TRACKING_STATUS_OPTIONS,
	TRACKING_STATUSES,
)
from easypost_shipping.tests.utils import mock_response

LB, IN = OUNCES_PER["Pound"], 1
KG, CM = OUNCES_PER["Kg"], 1 / 2.54


class TestParcelList(UnitTestCase):
	def test_converts_pounds_and_inches(self):
		parcels = get_parcel_list(
			[{"length": 12, "width": 8, "height": 4, "weight": 2.5, "count": 1}], LB, IN
		)
		self.assertEqual(parcels, [{"weight": 40.0, "length": 12.0, "width": 8.0, "height": 4.0}])

	def test_converts_kg_and_cm(self):
		parcels = get_parcel_list(
			[{"length": 30, "width": 20, "height": 10, "weight": 2, "count": 1}], KG, CM
		)
		self.assertEqual(parcels, [{"weight": 70.5, "length": 11.8, "width": 7.9, "height": 3.9}])

	def test_expands_count_into_separate_parcels(self):
		parcels = get_parcel_list(
			[{"length": 10, "width": 10, "height": 10, "weight": 1, "count": 3}], LB, IN
		)
		self.assertEqual(len(parcels), 3)
		parcels[0]["weight"] = 0
		self.assertEqual(parcels[1]["weight"], 16.0)

	def test_requires_all_dimensions(self):
		rows = [{"length": 10, "width": 0, "height": 10, "weight": 1, "count": 1}]
		self.assertRaisesRegex(
			frappe.ValidationError, "length, width and height", get_parcel_list, rows, LB, IN
		)

	def test_requires_weight(self):
		rows = [{"length": 1, "width": 1, "height": 1, "weight": 0, "count": 1}]
		self.assertRaises(frappe.ValidationError, get_parcel_list, rows, LB, IN)


RATES = (
	{"carrier": "FedEx", "service": "FEDEX_GROUND", "carrier_account_id": "ca_fedex"},
	{"carrier": "USPS", "service": "GroundAdvantage", "carrier_account_id": "ca_usps"},
	{"carrier": "UPS", "service": "Ground", "carrier_account_id": "ca_ups"},
)


class TestFilterRates(UnitTestCase):
	def test_empty_filters_keep_everything(self):
		self.assertEqual(filter_rates(list(RATES), set(), set()), list(RATES))

	def test_keeps_only_enabled_accounts(self):
		kept = filter_rates(list(RATES), {"ca_fedex", "ca_usps"}, set())
		self.assertEqual([r["carrier"] for r in kept], ["FedEx", "USPS"])

	def test_keeps_only_enabled_services(self):
		kept = filter_rates(list(RATES), set(), {("fedex", "FEDEX_GROUND")})
		self.assertEqual([r["service"] for r in kept], ["FEDEX_GROUND"])


class TestShipmentsAndOrders(UnitTestCase):
	def test_single_shipment_is_its_own_parcel(self):
		shipment = {
			"id": "shp_1",
			"tracking_code": "T1",
			"selected_rate": {"carrier": "USPS", "rate": "5.00"},
		}
		self.assertEqual(get_shipments(shipment), [shipment])
		self.assertEqual(get_booking(shipment)["shipment_amount"], 5.0)

	def test_order_lists_its_shipments(self):
		order = {"id": "order_1", "shipments": [{"id": "shp_1"}, {"id": "shp_2"}]}
		self.assertEqual(len(get_shipments(order)), 2)


class TestTrackingStatus(UnitTestCase):
	"""Tracking Status is the EasyPost tracker status, for all parcels of a Shipment."""

	def test_every_easypost_status_has_its_label(self):
		for slug, label in TRACKING_STATUSES.items():
			self.assertEqual(get_tracking_status([slug, slug]), label)

	def test_delivered_only_when_every_parcel_is_delivered(self):
		self.assertEqual(get_tracking_status(["delivered", "delivered"]), "Delivered")
		self.assertEqual(get_tracking_status(["delivered", "in_transit"]), "In Transit")

	def test_shipment_is_as_far_along_as_its_slowest_parcel(self):
		self.assertEqual(get_tracking_status(["out_for_delivery", "pre_transit"]), "Pre-Transit")
		self.assertEqual(
			get_tracking_status(["available_for_pickup", "out_for_delivery"]), "Out for Delivery"
		)

	def test_a_problem_on_any_parcel_is_the_status(self):
		self.assertEqual(get_tracking_status(["in_transit", "return_to_sender"]), "Return to Sender")
		self.assertEqual(get_tracking_status(["delivered", "failure"]), "Failure")
		self.assertEqual(get_tracking_status(["failure", "return_to_sender"]), "Return to Sender")

	def test_missing_and_new_statuses_are_unknown(self):
		self.assertEqual(get_tracking_status([]), "Unknown")
		self.assertEqual(get_tracking_status([None]), "Unknown")
		self.assertEqual(get_tracking_status(["a_status_easypost_adds_later"]), "Unknown")

	def test_options_are_the_labels_after_a_blank(self):
		self.assertEqual(TRACKING_STATUS_OPTIONS.split("\n"), ["", *TRACKING_STATUSES.values()])

	def test_final_statuses_are_options(self):
		self.assertTrue(set(FINAL_STATUSES) <= set(TRACKING_STATUSES.values()))


class TestEasyPostAddress(UnitTestCase):
	def test_maps_address_and_contact(self):
		address = frappe._dict(
			address_title="Warehouse",
			address_line1="1 Main St",
			address_line2=None,
			city="Austin",
			state="TX",
			pincode="78701",
			country_code="US",
		)
		contact = frappe._dict(first_name="Jane", last_name="Doe", phone="+1 555", email_id="j@x.com")

		result = get_easypost_address(address, contact, "Acme Inc")

		self.assertEqual(result["name"], "Jane Doe")
		self.assertEqual(result["company"], "Acme Inc")
		self.assertEqual(result["street2"], "")
		self.assertEqual(result["country"], "US")
		self.assertIs(result["residential"], False)

	def test_missing_contact_name_falls_back_to_company(self):
		address = frappe._dict(
			address_title="Dock", address_line1="1 Main St", country_code="US", is_residential=1
		)
		contact = frappe._dict(first_name=None, last_name=None, phone=None, email_id=None)

		result = get_easypost_address(address, contact, "Acme Inc")

		self.assertEqual(result["name"], "Acme Inc")
		self.assertIs(result["residential"], True)


class TestApiErrorMessage(UnitTestCase):
	def test_formats_field_errors(self):
		response = mock_response(
			422,
			{
				"error": {
					"message": "Missing required parameter.",
					"errors": [{"field": "shipment.parcel.weight", "message": "cannot be blank"}],
				}
			},
		)
		message = get_api_error_message(response.raise_for_status.side_effect)
		self.assertIn("Missing required parameter.", message)
		self.assertIn("shipment.parcel.weight: cannot be blank", message)

	def test_escapes_html(self):
		response = mock_response(400, {"error": {"message": "<b>bad</b>"}})
		message = get_api_error_message(response.raise_for_status.side_effect)
		self.assertNotIn("<b>", message)


class TestCustomsMessages(UnitTestCase):
	def error(self, payload: dict):
		return mock_response(400, {"error": payload}).raise_for_status.side_effect

	def test_a_customs_error_tells_the_user_what_to_do(self):
		message = get_api_error_message(
			self.error(
				{
					"message": "The request could not be understood by the server due to malformed syntax.",
					"errors": [
						{"field": None, "message": "Customs info error: missing required field: ContentsType"}
					],
				}
			)
		)
		self.assertIn("refused the customs details", message)
		self.assertIn("ContentsType", message)
		self.assertNotIn("malformed syntax", message)
		self.assertNotIn("None:", message)

	def test_the_generic_sentence_is_left_out_when_there_are_reasons(self):
		message = get_api_error_message(
			self.error(
				{
					"message": "The request could not be understood by the server due to malformed syntax.",
					"errors": [{"field": "to_address.zip", "message": "is invalid"}],
				}
			)
		)
		self.assertEqual(message, "to_address.zip: is invalid")

	def test_a_field_that_is_the_word_none_is_not_shown(self):
		message = get_api_error_message(
			self.error({"message": "Bad", "errors": [{"field": "None", "message": "Something is wrong"}]})
		)
		self.assertEqual(message, "Bad<br>Something is wrong")


US_ADDRESS = {"country": "US", "state": "TX", "city": "Austin"}


class TestCustomsReason(UnitTestCase):
	US = US_ADDRESS

	def test_a_domestic_address_needs_no_customs(self):
		self.assertIsNone(get_customs_reason(self.US, {"country": "US", "state": "NY", "city": "New York"}))

	def test_a_military_address_is_left_to_easypost(self):
		self.assertIsNone(get_customs_reason(self.US, {"country": "US", "state": "AP", "city": "FPO"}))

	def test_another_country_needs_customs(self):
		self.assertEqual(
			get_customs_reason(self.US, {"country": "CA", "state": "ON", "city": "Toronto"}), "international"
		)

	def test_the_check_stops_another_country_with_a_message_the_user_can_act_on(self):
		import frappe

		from easypost_shipping.easypost_shipping.shipping import check_no_customs_needed

		with self.assertRaises(frappe.ValidationError):
			check_no_customs_needed(self.US, {"country": "CA", "state": "ON", "city": "Toronto"})
		self.assertIn("Add Label Made Elsewhere", frappe.message_log[-1]["message"])
		frappe.clear_messages()

		check_no_customs_needed(self.US, {"country": "US", "state": "AP", "city": "FPO"})


class TestMilitaryCustoms(UnitTestCase):
	def test_military_addresses_are_found_by_state_or_city(self):
		for to in (
			{"state": "AP", "city": "FPO"},
			{"state": "Armed Forces Pacific", "city": "Anything"},
			{"state": "", "city": "apo"},
			{"state": "AE", "city": "DPO"},
		):
			self.assertTrue(is_military_address(to), to)
		self.assertFalse(is_military_address({"state": "NY", "city": "New York"}))
		self.assertFalse(is_military_address({}))

	def test_customs_info_is_a_merchandise_form_for_the_items(self):
		items = [
			{"description": "PLA", "quantity": 1, "weight": 112.0, "value": 82.63, "origin_country": "US"}
		]

		info = get_customs_info(items, "Jane Doe")

		self.assertEqual(info["contents_type"], "merchandise")
		self.assertEqual(info["restriction_type"], "none")
		self.assertIs(info["customs_certify"], True)
		self.assertEqual(info["customs_signer"], "Jane Doe")
		self.assertEqual(info["customs_items"], items)


class TestStatusInfo(UnitTestCase):
	def tracker(self, detail: str | None, status: str = "in_transit") -> dict:
		return {"status": status, "status_detail": detail}

	def test_each_detail_is_written_once_with_the_number_of_parcels(self):
		trackers = [self.tracker("arrived_at_destination")] * 7 + [self.tracker("out_for_delivery")] * 3

		self.assertEqual(get_status_info(trackers), "arrived_at_destination (7), out_for_delivery (3)")

	def test_one_parcel_has_no_number_and_a_missing_detail_takes_the_status(self):
		self.assertEqual(get_status_info([self.tracker("arrived_at_facility")]), "arrived_at_facility")
		self.assertEqual(get_status_info([self.tracker(None, "pre_transit")]), "pre_transit")
		self.assertEqual(get_status_info([{}]), "")

	def test_the_text_always_fits_the_field(self):
		trackers = [self.tracker(f"status_detail_number_{i}") for i in range(20)]

		info = get_status_info(trackers)

		self.assertEqual(len(info), 140)
		self.assertTrue(info.endswith("..."))
