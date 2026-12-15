# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from easypost_shipping.easypost_shipping import estimates
from easypost_shipping.tests.delivery_notes import COMPANY, ITEM, WAREHOUSE, make_customer, make_item
from easypost_shipping.tests.test_shipping import make_service_type
from easypost_shipping.tests.utils import enable_easypost, mock_response, patch_easypost

TEMPLATE = "_Test EP Estimate Box"
FROM = {"name": "Jane Doe", "country": "US", "state": "TX", "city": "Austin"}
TO = {"name": "John Roe", "country": "US", "state": "NY", "city": "New York"}
FPO = {"name": "John Roe", "country": "US", "state": "AP", "city": "FPO"}
PARCEL = {"weight": 100, "length": 10, "width": 10, "height": 10}
RATES = {
	"id": "shp_estimate_1",
	"rates": [
		{"id": "r1", "carrier": "UPS", "service": "Ground", "rate": "12.50", "currency": "USD"},
		{"id": "r2", "carrier": "USPS", "service": "Priority", "rate": "9.10", "currency": "USD"},
	],
}


def make_template():
	if not frappe.db.exists("Shipment Parcel Template", TEMPLATE):
		frappe.get_doc(
			doctype="Shipment Parcel Template",
			parcel_template_name=TEMPLATE,
			length=10,
			width=10,
			height=10,
			weight=1,
		).insert()


def make_customer_address(customer: str) -> str:
	return (
		frappe.get_doc(
			doctype="Address",
			address_title="_Test EP Estimate To",
			address_type="Shipping",
			address_line1="1 Test Street",
			city="New York",
			state="NY",
			pincode="10001",
			country="United States",
			links=[{"link_doctype": "Customer", "link_name": customer}],
		)
		.insert()
		.name
	)


def make_order(qty: int = 3):
	"""A draft Sales Order for an item that weighs 2 pounds a unit."""
	make_item(weight_per_unit=2, weight_uom="Pound")
	customer = make_customer()
	return frappe.get_doc(
		doctype="Sales Order",
		company=COMPANY,
		customer=customer,
		transaction_date=today(),
		delivery_date=add_days(today(), 3),
		shipping_address_name=make_customer_address(customer),
		items=[{"item_code": ITEM, "qty": qty, "rate": 10, "warehouse": WAREHOUSE}],
	).insert()


class TestEstimates(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_estimates_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_estimates_test")
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		enable_easypost()
		make_template()
		make_service_type("UPS", "Ground")
		make_service_type("USPS", "Priority")
		self.order = make_order()
		self.addCleanup(frappe.cache.delete_value, estimates.get_cache_key(self.order))

	def get_rates(self, to_address=TO, boxes: int = 1):
		with (
			patch.object(estimates, "get_virtual_shipment", return_value=None),
			patch.object(estimates, "get_rate_request", return_value=(FROM, to_address, [PARCEL])),
			patch_easypost(mock_response(200, RATES)) as request,
		):
			rates = estimates.get_estimate_rates("Sales Order", self.order.name, TEMPLATE, boxes)
		return rates, request

	def test_the_weight_is_split_over_the_boxes_and_each_box_adds_its_own_weight(self):
		settings = frappe._dict(parcel_weight_uom="Pound")

		one = estimates.get_order_parcels(self.order, TEMPLATE, 1, settings)
		two = estimates.get_order_parcels(self.order, TEMPLATE, 2, settings)

		self.assertEqual([p["weight"] for p in one], [7])  # 3 x 2 pounds, and a 1 pound box
		self.assertEqual([p["weight"] for p in two], [4, 4])  # 3 pounds each, and a 1 pound box
		self.assertEqual((one[0]["length"], one[0]["width"], one[0]["height"]), (10, 10, 10))

	def test_an_item_without_weight_stops_the_estimate_and_names_the_item(self):
		self.order.items[0].total_weight = 0

		with self.assertRaises(frappe.ValidationError):
			estimates.get_order_parcels(self.order, TEMPLATE, 1, frappe._dict(parcel_weight_uom="Pound"))
		self.assertIn("Weight Per Unit", frappe.message_log[-1]["message"])
		self.assertIn(ITEM, frappe.message_log[-1]["message"])
		frappe.clear_messages()

	def test_the_rates_come_back_cheapest_first(self):
		rates, request = self.get_rates()

		self.assertEqual(
			[(r["carrier"], r["service_name"]) for r in rates], [("USPS", "Priority"), ("UPS", "Ground")]
		)
		self.assertEqual(rates[0]["total_price"], 9.10)
		self.assertEqual(request.call_args.args, ("POST", "https://api.easypost.com/v2/shipments"))
		self.assertEqual(request.call_args.kwargs["json"]["shipment"]["reference"], self.order.name)

	def test_saving_the_estimate_keeps_the_quoted_cost_and_sets_the_shipping_service(self):
		self.get_rates()

		saved = estimates.save_estimate("Sales Order", self.order.name, "USPS", "Priority")

		self.assertEqual(saved, {"shipping_service": "USPS - Priority", "cost": 9.10, "currency": "USD"})
		values = frappe.db.get_value(
			"Sales Order",
			self.order.name,
			[
				"estimated_shipping_cost",
				"estimated_shipping_info",
				"shipping_service",
				"estimate_fingerprint",
			],
			as_dict=True,
		)
		self.assertEqual(values.estimated_shipping_cost, 9.10)
		self.assertEqual(values.shipping_service, "USPS - Priority")
		self.assertIn("USPS Priority, 9.1 USD", values.estimated_shipping_info)
		# 6 pounds, and a box of 1 in the weight unit of the settings. Its name differs from site to site.
		weight_uom = frappe.get_cached_doc("EasyPost Settings").parcel_weight_uom
		self.assertIn(f"1 parcel(s) of 3.72 {weight_uom}", values.estimated_shipping_info)
		self.assertTrue(values.estimate_fingerprint)
		self.assertTrue(
			frappe.db.exists(
				"Comment", {"reference_name": self.order.name, "content": ["like", "%Shipping estimate%"]}
			)
		)

	def test_a_rate_that_was_not_quoted_or_is_too_old_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			estimates.save_estimate("Sales Order", self.order.name, "USPS", "Priority")  # nothing was quoted
		frappe.clear_messages()

		self.get_rates()
		with self.assertRaises(frappe.ValidationError):
			estimates.save_estimate(
				"Sales Order", self.order.name, "FedEx", "Ground"
			)  # not one of the quoted rates
		frappe.clear_messages()
		self.assertIsNone(
			frappe.db.get_value("Sales Order", self.order.name, "estimated_shipping_cost") or None
		)

	def test_a_service_without_a_parcel_service_type_saves_the_cost_only(self):
		with patch.object(estimates, "find_service_type", return_value=None):
			self.get_rates()
			saved = estimates.save_estimate("Sales Order", self.order.name, "USPS", "Priority")

		self.assertIsNone(saved["shipping_service"])
		self.assertEqual(frappe.db.get_value("Sales Order", self.order.name, "estimated_shipping_cost"), 9.10)

	def test_the_estimate_is_outdated_when_the_items_change(self):
		self.assertIsNone(estimates.get_estimate_status("Sales Order", self.order.name))
		self.get_rates()
		estimates.save_estimate("Sales Order", self.order.name, "USPS", "Priority")

		self.assertEqual(estimates.get_estimate_status("Sales Order", self.order.name), "current")

		frappe.db.set_value("Sales Order Item", self.order.items[0].name, "qty", 9)
		self.assertEqual(estimates.get_estimate_status("Sales Order", self.order.name), "outdated")

	def test_a_military_address_is_refused_while_the_setting_is_off(self):
		frappe.db.set_single_value("EasyPost Settings", "military_shipping_enabled", 0)
		frappe.clear_document_cache("EasyPost Settings")

		with self.assertRaises(frappe.ValidationError):
			self.get_rates(to_address=FPO)
		self.assertIn("turned off", frappe.message_log[-1]["message"])
		frappe.clear_messages()

		frappe.db.set_single_value("EasyPost Settings", "military_shipping_enabled", 1)
		frappe.clear_document_cache("EasyPost Settings")
		rates, _request = self.get_rates(to_address=FPO)
		self.assertEqual(len(rates), 2)

	def test_an_estimate_to_another_country_sends_a_customs_form_of_the_order(self):
		toronto = {"name": "John Roe", "country": "CA", "state": "ON", "city": "Toronto"}
		frappe.db.set_single_value("EasyPost Settings", "international_shipping_enabled", 1)
		frappe.clear_document_cache("EasyPost Settings")

		rates, request = self.get_rates(to_address=toronto)

		form = request.call_args.kwargs["json"]["shipment"]["customs_info"]
		self.assertEqual(len(rates), 2)
		self.assertEqual(form["customs_items"][0]["quantity"], 3)
		self.assertEqual(form["customs_items"][0]["weight"], 96.0)

		_rates, request = self.get_rates()
		self.assertNotIn("customs_info", request.call_args.kwargs["json"]["shipment"])

	def test_the_number_of_boxes_is_checked(self):
		for boxes in (0, -1, estimates.MAX_BOXES + 1):
			with self.assertRaises(frappe.ValidationError):
				estimates.get_estimate_rates("Sales Order", self.order.name, TEMPLATE, boxes)
			frappe.clear_messages()

	def test_a_user_without_write_on_the_order_cannot_estimate(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")

		with self.assertRaises(frappe.PermissionError):
			estimates.get_estimate_rates("Sales Order", self.order.name, TEMPLATE, 1)
		with self.assertRaises(frappe.PermissionError):
			estimates.save_estimate("Sales Order", self.order.name, "USPS", "Priority")

	def test_the_fields_are_read_only_and_not_copied(self):
		meta = frappe.get_meta("Sales Order")
		for fieldname in ("estimated_shipping_cost", "estimated_shipping_info", "estimate_fingerprint"):
			field = meta.get_field(fieldname)
			self.assertEqual((field.read_only, field.no_copy), (1, 1), fieldname)


def make_quotation(qty: int = 3):
	"""A draft Quotation for a customer, for an item that weighs 2 pounds a unit."""
	make_item(weight_per_unit=2, weight_uom="Pound")
	customer = make_customer()
	return frappe.get_doc(
		doctype="Quotation",
		company=COMPANY,
		quotation_to="Customer",
		party_name=customer,
		transaction_date=today(),
		valid_till=add_days(today(), 30),
		shipping_address_name=make_customer_address(customer),
		items=[{"item_code": ITEM, "qty": qty, "rate": 10}],
	).insert()


class TestQuotationEstimates(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_quotation_estimates_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_quotation_estimates_test")
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		enable_easypost()
		make_template()
		make_service_type("UPS", "Ground")
		make_service_type("USPS", "Priority")
		self.quotation = make_quotation()
		self.addCleanup(frappe.cache.delete_value, estimates.get_cache_key(self.quotation))

	def get_rates(self):
		with (
			patch.object(estimates, "get_virtual_shipment", return_value=None),
			patch.object(estimates, "get_rate_request", return_value=(FROM, TO, [PARCEL])),
			patch_easypost(mock_response(200, RATES)),
		):
			return estimates.get_estimate_rates("Quotation", self.quotation.name, TEMPLATE, 1)

	def test_a_quotation_is_estimated_and_gets_the_shipping_service(self):
		rates = self.get_rates()
		saved = estimates.save_estimate("Quotation", self.quotation.name, "USPS", "Priority")

		self.assertEqual(rates[0]["service_name"], "Priority")
		self.assertEqual(saved["shipping_service"], "USPS - Priority")
		values = frappe.db.get_value(
			"Quotation", self.quotation.name, ["estimated_shipping_cost", "shipping_service"], as_dict=True
		)
		self.assertEqual((values.estimated_shipping_cost, values.shipping_service), (9.10, "USPS - Priority"))
		self.assertEqual(estimates.get_estimate_status("Quotation", self.quotation.name), "current")

	def test_the_quote_of_a_quotation_is_not_the_quote_of_a_sales_order_of_the_same_name(self):
		self.get_rates()

		self.assertNotEqual(
			estimates.get_cache_key(self.quotation),
			estimates.get_cache_key(frappe._dict(doctype="Sales Order", name=self.quotation.name)),
		)

	def test_the_shipment_goes_to_the_customer_of_the_quotation_and_none_for_a_lead(self):
		self.assertEqual(estimates.get_customer(self.quotation), self.quotation.party_name)
		self.assertIsNone(
			estimates.get_customer(frappe._dict(doctype="Quotation", quotation_to="Lead", party_name="X"))
		)

	def test_the_shipping_service_goes_from_the_quotation_to_the_sales_order(self):
		field = frappe.get_meta("Quotation").get_field("shipping_service")
		self.assertEqual((field.options, field.no_copy), ("Parcel Service Type", 0))
		for fieldname in ("estimated_shipping_cost", "estimated_shipping_info", "estimate_fingerprint"):
			self.assertEqual(frappe.get_meta("Quotation").get_field(fieldname).no_copy, 1, fieldname)

	def test_another_doctype_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			estimates.get_estimate_rates("Delivery Note", "X", TEMPLATE, 1)
		frappe.clear_messages()
