# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from easypost_shipping.easypost_shipping import estimates, service_catalog
from easypost_shipping.tests.test_estimates import FROM, PARCEL, TEMPLATE, TO, make_order, make_template
from easypost_shipping.tests.utils import enable_easypost, mock_response, patch_easypost

ACCOUNTS = [
	{"id": "ca_fedex", "type": "FedexAccount", "readable": "_Test EP FedEx", "billing_type": "carrier"},
	{"id": "ca_usps", "type": "UspsAccount", "readable": "_Test EP USPS", "billing_type": "easypost"},
]
METADATA = [
	{
		"name": "fedex",
		"type": "FedexAccount",
		"service_levels": [
			{"carrier": "fedex", "name": "FEDEX_GROUND", "human_readable": "FedEx Ground"},
			{"carrier": "fedex", "name": "FEDEX_2_DAY", "human_readable": None, "description": "2 days"},
		],
	},
	{"name": "usps", "type": "UspsAccount", "service_levels": [{"carrier": "usps", "name": "Priority"}]},
	{"name": "dhl", "type": "DhlExpressAccount", "service_levels": [{"carrier": "dhl", "name": "Express"}]},
]


def services_of(carrier: str) -> dict:
	return dict(
		frappe.get_all(
			"Parcel Service Type",
			filters={"parcel_service": carrier},
			fields=["parcel_service_type", "description"],
			as_list=True,
		)
	)


class TestCarriersAnswer(UnitTestCase):
	def test_the_answer_can_be_a_list_or_an_object_with_the_carriers(self):
		self.assertEqual(service_catalog.get_carriers(METADATA), METADATA)
		self.assertEqual(service_catalog.get_carriers({"carriers": METADATA}), METADATA)
		self.assertEqual(service_catalog.get_carriers(None), [])


class TestServiceCatalog(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_service_catalog_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_service_catalog_test")
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")

	def test_each_service_of_a_synced_carrier_becomes_an_enabled_service_type(self):
		added = service_catalog.add_carrier_services(ACCOUNTS, METADATA)

		self.assertEqual(added, 3)
		self.assertEqual(
			services_of("_Test EP FedEx"), {"FEDEX_GROUND": "FedEx Ground", "FEDEX_2_DAY": "2 days"}
		)
		self.assertEqual(list(services_of("_Test EP USPS")), ["Priority"])
		self.assertTrue(
			frappe.db.get_value("Parcel Service Type", "_Test EP FedEx - FEDEX_GROUND", "enabled")
		)
		self.assertFalse(
			frappe.db.exists("Parcel Service Type", {"parcel_service_type": "Express"})
		)  # no account

	def test_fedex_ground_accepts_home_delivery(self):
		service_catalog.add_carrier_services(ACCOUNTS, METADATA)

		ground = frappe.get_doc("Parcel Service Type", "_Test EP FedEx - FEDEX_GROUND")
		two_day = frappe.get_doc("Parcel Service Type", "_Test EP FedEx - FEDEX_2_DAY")

		self.assertEqual(ground.get_service_codes(), ["FEDEX_GROUND", "GROUND_HOME_DELIVERY"])
		self.assertEqual(two_day.get_service_codes(), ["FEDEX_2_DAY"])

	def test_a_service_that_is_there_is_not_changed(self):
		service_catalog.add_carrier_services(ACCOUNTS, METADATA)
		frappe.db.set_value("Parcel Service Type", "_Test EP FedEx - FEDEX_GROUND", "enabled", 0)

		added = service_catalog.add_carrier_services(ACCOUNTS, METADATA)

		self.assertEqual(added, 0)
		self.assertFalse(
			frappe.db.get_value("Parcel Service Type", "_Test EP FedEx - FEDEX_GROUND", "enabled")
		)

	def test_a_quoted_service_and_its_carrier_are_added(self):
		rates = [
			{"carrier": "_Test EP UPS", "service": "Ground"},
			{"carrier": "_Test EP UPS", "service": "Ground"},
		]

		self.assertEqual(service_catalog.add_quoted_services(rates), 1)
		self.assertTrue(frappe.db.exists("Parcel Service", "_Test EP UPS"))
		self.assertEqual(list(services_of("_Test EP UPS")), ["Ground"])
		self.assertEqual(service_catalog.add_quoted_services([{"carrier": None, "service": "X"}]), 0)

	def test_sync_carrier_accounts_also_adds_the_services(self):
		enable_easypost()
		settings = frappe.get_single("EasyPost Settings")

		with patch_easypost(
			mock_response(200, ACCOUNTS), mock_response(200, {"carriers": METADATA})
		) as request:
			synced = settings.sync_carrier_accounts()

		self.assertEqual(synced, 2)
		self.assertEqual(request.call_args.args[1], "https://api.easypost.com/v2/metadata/carriers")
		self.assertEqual(request.call_args.kwargs["params"], {"types": "service_levels"})
		self.assertEqual(list(services_of("_Test EP USPS")), ["Priority"])

	def test_the_accounts_are_synced_when_easypost_does_not_give_the_services(self):
		enable_easypost()
		settings = frappe.get_single("EasyPost Settings")

		with patch_easypost(mock_response(200, ACCOUNTS), mock_response(500, {"error": {"message": "Down"}})):
			synced = settings.sync_carrier_accounts()

		self.assertEqual(synced, 2)
		self.assertEqual(len(frappe.get_single("EasyPost Settings").carrier_accounts), 2)
		self.assertIn("added when Compare Rates quotes them", str(frappe.message_log[-1]))
		frappe.clear_messages()


class TestQuotedServicesAreNotHidden(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_quoted_services_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_quoted_services_test")
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		enable_easypost()
		make_template()
		self.order = make_order()
		self.addCleanup(frappe.cache.delete_value, estimates.get_cache_key(self.order))

	def test_a_rate_of_a_service_that_was_missing_is_shown_and_its_service_added(self):
		# One service exists, so the filter of the enabled services is on.
		service_catalog.make_service_type("_Test EP UPS", "Ground")
		answer = {
			"id": "shp_1",
			"rates": [
				{
					"id": "r1",
					"carrier": "_Test EP UPS",
					"service": "Ground",
					"rate": "12.50",
					"currency": "USD",
				},
				{
					"id": "r2",
					"carrier": "_Test EP USPS",
					"service": "Priority",
					"rate": "9.10",
					"currency": "USD",
				},
			],
		}

		with (
			patch.object(estimates, "get_virtual_shipment", return_value=None),
			patch.object(estimates, "get_rate_request", return_value=(FROM, TO, [PARCEL])),
			patch_easypost(mock_response(200, answer)),
		):
			rates = estimates.get_estimate_rates("Sales Order", self.order.name, TEMPLATE, 1)

		self.assertEqual([r["service_name"] for r in rates], ["Priority", "Ground"])
		self.assertEqual(list(services_of("_Test EP USPS")), ["Priority"])

	def test_a_disabled_service_stays_hidden(self):
		service_catalog.make_service_type("_Test EP UPS", "Ground")
		service_catalog.make_service_type("_Test EP USPS", "Priority")
		frappe.db.set_value("Parcel Service Type", "_Test EP USPS - Priority", "enabled", 0)
		frappe.clear_document_cache("Parcel Service Type", "_Test EP USPS - Priority")
		answer = {
			"id": "shp_1",
			"rates": [
				{
					"id": "r1",
					"carrier": "_Test EP UPS",
					"service": "Ground",
					"rate": "12.50",
					"currency": "USD",
				},
				{
					"id": "r2",
					"carrier": "_Test EP USPS",
					"service": "Priority",
					"rate": "9.10",
					"currency": "USD",
				},
			],
		}

		with (
			patch.object(estimates, "get_virtual_shipment", return_value=None),
			patch.object(estimates, "get_rate_request", return_value=(FROM, TO, [PARCEL])),
			patch_easypost(mock_response(200, answer)),
		):
			rates = estimates.get_estimate_rates("Sales Order", self.order.name, TEMPLATE, 1)

		self.assertEqual([r["service_name"] for r in rates], ["Ground"])
