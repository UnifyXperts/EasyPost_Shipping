import json
from unittest.mock import patch

import frappe
import requests
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime

from easypost_shipping.easypost_shipping import logs
from easypost_shipping.easypost_shipping.doctype.easypost_log.easypost_log import EasyPostLog
from easypost_shipping.easypost_shipping.easypost_client import EasyPostClient
from easypost_shipping.tests.utils import REQUESTS_TARGET, mock_response, patch_easypost

API_KEY = "EZTK_secret_key_value"


class TestEasyPostLog(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_log_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_log_test")
		self.client = EasyPostClient(API_KEY, shipment="SHIPMENT-TEST-1")

	def test_successful_call_is_logged_with_both_bodies(self):
		with patch_easypost(mock_response(200, {"id": "order_123", "status": "ok"})):
			self.client.request("POST", "orders", json={"order": {"reference": "SHIPMENT-TEST-1"}})

		log = last_log()
		self.assertEqual(
			(log.direction, log.method, log.endpoint, log.status_code, log.easypost_id, log.shipment),
			("API Call", "POST", "orders", 200, "order_123", "SHIPMENT-TEST-1"),
		)
		self.assertEqual(json.loads(log.request_body), {"order": {"reference": "SHIPMENT-TEST-1"}})
		self.assertEqual(json.loads(log.response_body)["status"], "ok")
		self.assertIsNotNone(log.duration_ms)

	def test_the_account_number_of_a_customer_is_not_logged(self):
		payment = {"type": "RECEIVER", "account": "123456789", "postal_code": "80234"}
		body = {"order": {"shipments": [{"options": {"payment": payment}}]}}
		response = {"id": "order_123", "shipments": [{"options": {"payment": payment}}]}

		with patch_easypost(mock_response(200, response)):
			self.client.request("POST", "orders", json=body)

		log = last_log()
		self.assertNotIn("123456789", log.request_body + log.response_body)
		self.assertIn("****6789", log.request_body)
		self.assertIn("****6789", log.response_body)
		self.assertEqual(payment["account"], "123456789")  # the body that EasyPost got is not changed

	def test_failed_call_is_logged_and_still_raises(self):
		with patch_easypost(mock_response(422, {"error": {"message": "Invalid zip"}})):
			self.assertRaises(requests.HTTPError, self.client.request, "GET", "orders/order_1")

		log = last_log()
		self.assertEqual((log.status_code, log.error), (422, "HTTPError"))
		self.assertIn("Invalid zip", log.response_body)

	def test_call_without_an_answer_is_logged(self):
		with patch(REQUESTS_TARGET, side_effect=requests.ConnectionError()):
			self.assertRaises(requests.ConnectionError, self.client.request, "GET", "orders/order_1")

		log = last_log()
		self.assertEqual((log.status_code, log.error, log.response_body), (0, "ConnectionError", None))

	def test_api_key_is_never_logged(self):
		with patch_easypost(mock_response(200, {"id": "shp_1"})):
			self.client.request("GET", "shipments/shp_1")

		self.assertNotIn(API_KEY, frappe.as_json(last_log().as_dict()))

	def test_large_body_is_cut(self):
		with patch_easypost(mock_response(200, {"id": "order_1", "rates": "x" * (logs.MAX_BODY + 50)})):
			self.client.request("GET", "orders/order_1")

		body = last_log().response_body
		self.assertLessEqual(len(body), logs.MAX_BODY + 50)
		self.assertTrue(body.endswith("(cut, the body was longer)"))

	def test_refused_webhook_keeps_only_the_body_size(self):
		logs.log_webhook(b"<fake event>", 403, error="Invalid signature")

		log = last_log()
		self.assertEqual((log.direction, log.status_code, log.error), ("Webhook", 403, "Invalid signature"))
		self.assertEqual(json.loads(log.request_body), {"refused_body_bytes": 12})

	def test_accepted_webhook_keeps_the_event(self):
		event = {"id": "evt_9", "description": "tracker.updated", "result": {"status": "delivered"}}
		logs.log_webhook(json.dumps(event).encode(), 200, event, shipment="SHIPMENT-TEST-1")

		log = last_log()
		self.assertEqual((log.easypost_id, log.shipment), ("evt_9", "SHIPMENT-TEST-1"))
		self.assertEqual(json.loads(log.request_body)["result"]["status"], "delivered")

	def test_old_rows_are_cleared(self):
		logs.log_webhook(b"{}", 403, error="old")
		old = last_log()
		frappe.db.set_value("EasyPost Log", old.name, "creation", add_days(now_datetime(), -40))
		logs.log_webhook(b"{}", 403, error="new")

		EasyPostLog.clear_old_logs(days=30)

		self.assertFalse(frappe.db.exists("EasyPost Log", old.name))
		self.assertTrue(frappe.db.exists("EasyPost Log", {"error": "new"}))


def last_log():
	return frappe.get_last_doc("EasyPost Log")
