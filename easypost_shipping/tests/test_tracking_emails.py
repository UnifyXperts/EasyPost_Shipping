# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_days, today

from easypost_shipping.easypost_shipping import tracking_emails
from easypost_shipping.easypost_shipping.tracking_emails import get_tracking

MAKE = "easypost_shipping.easypost_shipping.tracking_emails.make"
SKIP_HOOK = "easypost_shipping.tests.test_tracking_emails.skip_every_shipment"
SKIP_REASON = "The store emails this customer."


def skip_every_shipment(doc) -> str:
	return SKIP_REASON


class TestTrackingPairs(UnitTestCase):
	def test_links_pair_with_numbers_only_when_counts_match(self):
		self.assertEqual(
			get_tracking("A1, A2", "u1, u2"), [{"number": "A1", "url": "u1"}, {"number": "A2", "url": "u2"}]
		)
		self.assertEqual(
			get_tracking("A1, A2", "u1"), [{"number": "A1", "url": None}, {"number": "A2", "url": None}]
		)


class TestTrackingEmails(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("tracking_email_test")
		self.addCleanup(frappe.db.rollback, save_point="tracking_email_test")
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		tracking_emails.ensure_template()

	def make_shipment(self, awb="TRK1", email="a@example.com", **values):
		shipment = frappe.new_doc("Shipment")
		shipment.update(
			{
				"awb_number": awb,
				"tracking_url": f"https://t.test/{awb}",
				"carrier": "USPS",
				"tracking_email_address": email,
				"delivery_to": "Ann",
				"tracking_status": "Pre-Transit",
				**values,
			}
		)
		shipment.set_new_name()
		shipment.db_insert()
		frappe.db.set_value("Shipment", shipment.name, "docstatus", 1)
		return shipment.name

	def test_sent_once_and_again_only_for_new_tracking(self):
		name = self.make_shipment()
		with patch(MAKE) as make:
			self.assertEqual(tracking_emails.send_tracking_email(name), "Sent")
			self.assertEqual(tracking_emails.send_tracking_email(name), "Sent")
			self.assertEqual(make.call_count, 1)
			self.assertEqual(make.call_args.kwargs["recipients"], ["a@example.com"])
			frappe.db.set_value("Shipment", name, "awb_number", "TRK2")
			tracking_emails.send_tracking_email(name)
			self.assertEqual(make.call_count, 2)
			self.assertIn("TRK1", make.call_args.kwargs["content"])

	def test_pending_list_leaves_out_sent_and_delivered(self):
		sent, delivered, pending = (
			self.make_shipment("S1"),
			self.make_shipment("D1", tracking_status="Delivered"),
			self.make_shipment("P1"),
		)
		frappe.db.set_value("Shipment", sent, "tracking_email_awb", "S1")
		found = tracking_emails.get_pending_shipments(3)
		self.assertIn(pending, found)
		self.assertNotIn(sent, found)
		self.assertNotIn(delivered, found)

	def test_no_address_fails_once_without_an_error_log_and_waits_for_an_address(self):
		name = self.make_shipment("N1", email=None)
		self.assertIn(name, tracking_emails.get_pending_shipments(3))  # not told yet
		with patch(MAKE) as make, patch("frappe.log_error") as log:
			self.assertEqual(tracking_emails.send_tracking_email(name), "Failed")
			make.assert_not_called()
			log.assert_not_called()
		self.assertTrue(frappe.db.get_value("Shipment", name, "tracking_email_note"))
		self.assertEqual(frappe.db.get_value("Shipment", name, "tracking_email_tries") or 0, 0)

		self.assertNotIn(name, tracking_emails.get_pending_shipments(3))  # the next day it is left alone

		frappe.db.set_value("Shipment", name, "tracking_email_address", "late@example.com")
		self.assertIn(name, tracking_emails.get_pending_shipments(3))  # it has an address now
		with patch(MAKE):
			self.assertEqual(tracking_emails.send_tracking_email(name), "Sent")

	def test_send_error_is_recorded(self):
		name = self.make_shipment("E1")
		with patch(MAKE, side_effect=Exception("SMTP down")), patch("frappe.log_error") as log:
			self.assertEqual(tracking_emails.send_tracking_email(name), "Failed")
			log.assert_called_once()
		self.assertEqual(frappe.db.get_value("Shipment", name, "tracking_email_note"), "SMTP down")
		self.assertEqual(frappe.db.get_value("Shipment", name, "tracking_email_tries"), 1)

	def test_a_failed_email_is_tried_the_number_of_times_that_is_set_and_then_left_alone(self):
		name = self.make_shipment("T1")
		for tries in (1, 2, 3):
			self.assertIn(name, tracking_emails.get_pending_shipments(3, 3), f"before try {tries}")
			with patch(MAKE, side_effect=Exception("SMTP down")), patch("frappe.log_error"):
				tracking_emails.send_tracking_email(name)

		self.assertEqual(frappe.db.get_value("Shipment", name, "tracking_email_tries"), 3)
		self.assertNotIn(name, tracking_emails.get_pending_shipments(3, 3))
		self.assertIn(name, tracking_emails.get_pending_shipments(3, 5))  # a higher setting tries more

		with patch(MAKE) as make:  # the button still works, and a send ends the tries
			self.assertEqual(tracking_emails.send_tracking_email(name, force=True), "Sent")
			make.assert_called_once()
		self.assertEqual(frappe.db.get_value("Shipment", name, "tracking_email_tries"), 0)
		self.assertNotIn(name, tracking_emails.get_pending_shipments(3, 3))

	def test_a_new_tracking_number_starts_the_tries_again(self):
		name = self.make_shipment("T2")
		for _try in range(3):
			with patch(MAKE, side_effect=Exception("SMTP down")), patch("frappe.log_error"):
				tracking_emails.send_tracking_email(name)
		self.assertNotIn(name, tracking_emails.get_pending_shipments(3, 3))

		frappe.db.set_value("Shipment", name, "awb_number", "T2-NEW")

		self.assertIn(name, tracking_emails.get_pending_shipments(3, 3))

	def test_the_number_of_tries_comes_from_the_settings(self):
		for value, expected in ((None, 3), (5, 5), (1, 1), (0, 1)):
			settings = frappe._dict(tracking_email_max_tries=value)
			self.assertEqual(tracking_emails.get_max_tries(settings), expected, value)
		self.assertEqual(
			frappe.get_meta("EasyPost Settings").get_field("tracking_email_max_tries").default, "3"
		)

	def test_a_shipment_that_a_hook_skips_is_not_sent_but_the_button_can_force(self):
		name = self.make_shipment("M1")
		with patch(MAKE) as make, patch.object(tracking_emails, "get_skip_reason", return_value=SKIP_REASON):
			self.assertEqual(tracking_emails.send_tracking_email(name), "Skipped")
			self.assertEqual(frappe.db.get_value("Shipment", name, "tracking_email_note"), SKIP_REASON)
			make.assert_not_called()
			self.assertNotIn(name, tracking_emails.get_pending_shipments(3))
			self.assertEqual(tracking_emails.send_tracking_email(name, force=True), "Sent")

	def test_the_skip_reason_comes_from_the_hook_of_another_app(self):
		with patch.object(tracking_emails.frappe, "get_hooks", return_value=[SKIP_HOOK]):
			self.assertEqual(tracking_emails.get_skip_reason(None), SKIP_REASON)
		with patch.object(tracking_emails.frappe, "get_hooks", return_value=[]):
			self.assertIsNone(tracking_emails.get_skip_reason(None))

	def test_job_runs_once_a_day_at_the_set_time(self):
		settings = frappe.get_single("EasyPost Settings")
		settings.update(
			{
				"enabled": 1,
				"use_test_environment": 0,
				"send_tracking_emails": 1,
				"tracking_email_time": "00:00:00",
				"tracking_email_template": tracking_emails.TEMPLATE,
				"tracking_emails_last_run": add_days(today(), -1),
			}
		)
		self.assertTrue(tracking_emails.is_due(settings))
		settings.tracking_emails_last_run = today()
		self.assertFalse(tracking_emails.is_due(settings))
		settings.tracking_emails_last_run = add_days(today(), -1)
		settings.use_test_environment = 1
		self.assertFalse(tracking_emails.is_due(settings))
