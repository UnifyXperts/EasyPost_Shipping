# Copyright (c) 2026, UnifyXperts and contributors
# See license.txt
#
# This test is in tests/, not in the DocType folder. For a test in a DocType folder, Frappe makes the
# ERPNext test records of every linked DocType (UOM leads to Company), and commits them to the site.

from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.tests.utils import REQUESTS_TARGET, mock_response, patch_easypost

CARRIER_ACCOUNTS = [
	{"id": "ca_usps", "readable": "USPS", "description": "Main USPS"},
	{"id": "ca_ups", "type": "UpsAccount", "reference": "UPS ref"},
]


def save_settings(**values):
	settings = frappe.get_single("EasyPost Settings")
	settings.update(values)
	settings.save()
	return settings


def new_key(prefix: str = "EZTK") -> str:
	"""A key no earlier save used, so the save always counts as a key change."""
	return f"{prefix}_{frappe.generate_hash(length=10)}"


class TestEasyPostSettings(IntegrationTestCase):
	def setUp(self):
		# Cleanups run last-in first-out, so this clears the cached note after the rollback below.
		self.addCleanup(frappe.clear_cache, doctype="Shipment")
		self.addCleanup(frappe.clear_cache, doctype="Shipment Parcel Template")
		frappe.db.savepoint("easypost_settings_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_settings_test")
		# The cached settings outlive the rollback.
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")

	def test_valid_key_is_checked_against_easypost(self):
		key = new_key()
		with patch_easypost(mock_response(200)) as request:
			save_settings(enabled=1, use_test_environment=1, test_api_key=key)

		method, url = request.call_args.args
		self.assertEqual((method, url), ("GET", "https://api.easypost.com/v2/addresses"))
		self.assertEqual(request.call_args.kwargs["auth"], (key, ""))

	def test_invalid_key_is_rejected(self):
		with patch_easypost(mock_response(401)), self.assertRaisesRegex(frappe.ValidationError, "Invalid"):
			save_settings(enabled=1, use_test_environment=1, test_api_key=new_key())

	def test_other_api_errors_are_reported(self):
		with patch_easypost(mock_response(500)), self.assertRaisesRegex(frappe.ValidationError, "500"):
			save_settings(enabled=1, use_test_environment=1, test_api_key=new_key())

	def test_network_errors_are_reported(self):
		with (
			patch(REQUESTS_TARGET, side_effect=requests.ConnectionError()),
			self.assertRaisesRegex(frappe.ValidationError, "did not answer"),
		):
			save_settings(enabled=1, use_test_environment=1, test_api_key=new_key())

	def test_disabled_settings_do_not_call_easypost(self):
		with patch_easypost(mock_response(200)) as request:
			save_settings(enabled=0)

		request.assert_not_called()

	def test_save_without_a_key_change_does_not_call_easypost(self):
		with patch_easypost(mock_response(200)):
			save_settings(enabled=1, use_test_environment=1, test_api_key=new_key())

		with patch_easypost(mock_response(500)) as request:
			save_settings(box_tare_weight=0.5)

		request.assert_not_called()

	def test_environment_selects_api_key(self):
		test_key, production_key = new_key(), new_key("EZAK")
		with patch_easypost(mock_response(200)):
			settings = save_settings(
				enabled=1, use_test_environment=0, test_api_key=test_key, production_api_key=production_key
			)
			self.assertEqual(settings.get_api_key(), production_key)

			settings = save_settings(use_test_environment=1)
			self.assertEqual(settings.get_api_key(), test_key)

	def test_client_requires_enabled_settings(self):
		save_settings(enabled=0)
		self.assertRaises(frappe.ValidationError, get_easypost_client)

	def test_sync_adds_new_accounts_drops_removed_ones_and_keeps_enabled(self):
		with patch_easypost(mock_response(200)):
			settings = save_settings(
				enabled=1,
				use_test_environment=1,
				test_api_key=new_key(),
				carrier_accounts=[
					{"carrier_account_id": "ca_usps", "carrier": "USPS", "enabled": 0},
					{"carrier_account_id": "ca_gone", "carrier": "DHL", "enabled": 1},
				],
			)

		with patch_easypost(mock_response(200, CARRIER_ACCOUNTS)):
			self.assertEqual(settings.sync_carrier_accounts(), 2)

		rows = {row.carrier_account_id: row for row in settings.carrier_accounts}
		self.assertEqual(set(rows), {"ca_usps", "ca_ups"})
		self.assertEqual(rows["ca_usps"].enabled, 0)
		self.assertEqual((rows["ca_ups"].carrier, rows["ca_ups"].enabled), ("UpsAccount", 1))
		self.assertTrue(frappe.db.exists("Parcel Service", "UpsAccount"))

	def test_account_ids_are_enabled_rows_of_one_carrier(self):
		settings = frappe.get_single("EasyPost Settings")
		settings.set(
			"carrier_accounts",
			[
				{"carrier_account_id": "ca_usps", "carrier": "USPS", "enabled": 1},
				{"carrier_account_id": "ca_usps_off", "carrier": "USPS", "enabled": 0},
				{"carrier_account_id": "ca_ups", "carrier": "UPS", "enabled": 1},
			],
		)

		self.assertEqual(settings.get_account_ids(), ["ca_usps", "ca_ups"])
		self.assertEqual(settings.get_account_ids("usps"), ["ca_usps"])

	def test_units_note_follows_the_settings_and_labels_stay_plain(self):
		save_settings(enabled=0, parcel_weight_uom="KG", parcel_length_uom="Centimeter")

		note = frappe.get_meta("Shipment").get_field("easypost_parcel_units").options
		self.assertIn("Parcel lengths are in centimeters.", note)
		self.assertIn("Parcel weights and Total Weight are in kilograms.", note)

		parcel = frappe.get_meta("Shipment Parcel")
		self.assertEqual(
			[parcel.get_label(field) for field in ("weight", "length", "width", "height")],
			["Weight", "Length", "Width", "Height"],
		)
		self.assertEqual(frappe.get_meta("Shipment").get_label("total_weight"), "Total Weight")

		template = frappe.get_meta("Shipment Parcel Template")
		self.assertEqual(template.get_label("weight"), "Weight")
		self.assertIn(
			"Lengths are in centimeters. Weight is the weight of the empty box, in kilograms.",
			template.get_field("easypost_template_units").options,
		)

	def test_unit_factors(self):
		settings = frappe.get_single("EasyPost Settings")
		settings.update({"parcel_weight_uom": "Kg", "parcel_length_uom": "Centimeter"})
		ounces, inches = settings.get_unit_factors()

		self.assertAlmostEqual(ounces, 35.27396195)
		self.assertAlmostEqual(inches, 1 / 2.54)

	def test_every_setting_is_on_one_of_three_tabs(self):
		fields = frappe.get_meta("EasyPost Settings").fields
		tabs = [f.label for f in fields if f.fieldtype == "Tab Break"]

		self.assertEqual(tabs, ["Connection", "Shipping", "Customers"])
		self.assertEqual(fields[0].fieldtype, "Tab Break")

	def test_each_setting_is_on_the_tab_that_names_it(self):
		tab_of, tab = {}, None
		for field in frappe.get_meta("EasyPost Settings").fields:
			if field.fieldtype == "Tab Break":
				tab = field.label
			tab_of[field.fieldname] = tab

		for fieldname, expected in (
			("enabled", "Connection"),
			("production_api_key", "Connection"),
			("webhook_secret", "Connection"),
			("carrier_accounts", "Shipping"),
			("box_tare_weight", "Shipping"),
			("label_size", "Shipping"),
			("default_pickup_contact", "Shipping"),
			("military_shipping_enabled", "Shipping"),
			("send_tracking_emails", "Customers"),
			("bill_customer_accounts", "Customers"),
		):
			self.assertEqual(tab_of[fieldname], expected, fieldname)
