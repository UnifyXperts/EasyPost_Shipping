import hashlib
import hmac
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from easypost_shipping.easypost_shipping import webhook
from easypost_shipping.tests.test_shipping import get_order, make_shipment
from easypost_shipping.tests.utils import mock_response, patch_easypost

SECRET = "wh_secret_Ä"  # not ASCII, so the NFKD step is tested too


def sign(raw: bytes, secret: str = SECRET) -> str:
	import unicodedata

	key = unicodedata.normalize("NFKD", secret).encode()
	return "hmac-sha256-hex=" + hmac.new(key, raw, hashlib.sha256).hexdigest()


def tracker_event(**tracker) -> dict:
	return {"id": "evt_1", "object": "Event", "description": "tracker.updated", "result": tracker}


class TestEasyPostWebhook(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_webhook_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_webhook_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		settings = frappe.get_single("EasyPost Settings")
		settings.update(
			{"enabled": 1, "use_test_environment": 1, "test_api_key": "EZTK_test", "webhook_secret": SECRET}
		)
		with patch_easypost(mock_response(200)):
			settings.save()

		self.shipment = make_shipment()
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		self.refresh = patch.object(webhook, "queue_refresh").start()
		self.addCleanup(patch.stopall)

	def test_signed_event_for_a_one_parcel_shipment_queues_a_refresh(self):
		self.shipment.db_set({"service_provider": "EasyPost", "shipment_id": "shp_abc123"})

		result = self.post(tracker_event(shipment_id="shp_abc123", tracking_code="9400111"))

		self.assertEqual(result, {"success": True})
		self.refresh.assert_called_once_with(self.shipment.name)

	def test_multi_parcel_shipment_is_found_by_tracking_code(self):
		self.shipment.db_set(
			{"service_provider": "EasyPost", "shipment_id": "order_abc", "awb_number": "TRK1, TRK2"}
		)

		self.post(tracker_event(shipment_id="shp_other", tracking_code="TRK2"))
		self.refresh.assert_called_once_with(self.shipment.name)

		# TRK1 is part of TRK12, but only an exact code may match.
		self.refresh.reset_mock()
		self.shipment.db_set("awb_number", "TRK12, TRK13")
		self.post(tracker_event(tracking_code="TRK1"))
		self.refresh.assert_not_called()

	def test_wrong_signature_is_refused(self):
		raw = json.dumps(tracker_event(shipment_id="shp_abc123")).encode()
		result = self.post_raw(raw, sign(raw, "another secret"))

		self.assertEqual(result, {"success": False})
		self.assertEqual(frappe.local.response["http_status_code"], 403)
		self.refresh.assert_not_called()

	def test_no_secret_in_settings_refuses_every_event(self):
		frappe.db.set_single_value("EasyPost Settings", "webhook_secret", None)
		frappe.db.delete("__Auth", {"doctype": "EasyPost Settings", "fieldname": "webhook_secret"})
		frappe.clear_document_cache("EasyPost Settings", "EasyPost Settings")

		self.post(tracker_event(shipment_id="shp_abc123"))

		self.assertEqual(frappe.local.response["http_status_code"], 403)

	def test_other_events_and_unknown_shipments_get_200_and_no_job(self):
		self.assertEqual(self.post({"description": "batch.created", "result": {}}), {"success": True})
		self.assertEqual(self.post(tracker_event(shipment_id="shp_unknown")), {"success": True})
		self.assertEqual(self.post(tracker_event(tracking_code="TRK%")), {"success": True})
		self.refresh.assert_not_called()

	def test_refresh_marks_a_delivered_shipment_completed(self):
		self.shipment.db_set(
			{"service_provider": "EasyPost", "shipment_id": "order_test_1", "status": "Booked"}
		)

		with patch_easypost(mock_response(200, get_order(self.shipment.name, status="delivered"))):
			webhook.refresh_tracking(self.shipment.name)

		self.shipment.reload()
		self.assertEqual((self.shipment.tracking_status, self.shipment.status), ("Delivered", "Completed"))

	def post(self, event: dict):
		raw = json.dumps(event).encode()
		return self.post_raw(raw, sign(raw))

	def post_raw(self, raw: bytes, signature: str):
		frappe.local.response = frappe._dict()
		frappe.local.request = Request(
			EnvironBuilder(method="POST", data=raw, headers={"X-Hmac-Signature": signature}).get_environ()
		)
		return webhook.easypost_webhook()
