# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""EasyPost tracker webhook.

A signed event only tells the app which Shipment to refresh. The tracking data itself is read
again from the EasyPost API, so a replayed or reordered event cannot write old data.
"""

import hashlib
import hmac
import json
import re
import unicodedata

import frappe

from easypost_shipping.easypost_shipping.logs import log_webhook
from easypost_shipping.easypost_shipping.payloads import EASYPOST_PROVIDER

SIGNATURE_HEADER = "X-Hmac-Signature"
SIGNATURE_PREFIX = "hmac-sha256-hex="
TRACKER_EVENTS = ("tracker.created", "tracker.updated")
EASYPOST_ID = re.compile(r"shp_[A-Za-z0-9_]+")
TRACKING_CODE = re.compile(r"[A-Za-z0-9]+")
PATH = "/api/method/easypost_shipping.easypost_shipping.webhook.easypost_webhook"


# EasyPost calls it without a login. The HMAC signature of the body is checked before anything else.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
def easypost_webhook():
	"""Receive an EasyPost event. The signature is checked before the body is read."""
	settings = frappe.get_cached_doc("EasyPost Settings")
	secret = settings.get_password("webhook_secret", raise_exception=False)
	raw = frappe.request.get_data()

	if not (
		settings.enabled
		and secret
		and is_valid_signature(raw, frappe.get_request_header(SIGNATURE_HEADER), secret)
	):
		return refuse(raw, 403, "Webhook disabled, no secret, or invalid signature")

	try:
		event = json.loads(raw)
	except ValueError:
		return refuse(raw, 400, "Body is not JSON")

	# EasyPost disables a webhook that fails often, so an event the app does not use still gets 200.
	shipment = None
	if isinstance(event, dict) and event.get("description") in TRACKER_EVENTS:
		if shipment := find_shipment(event.get("result") or {}):
			queue_refresh(shipment)
	log_webhook(raw, 200, event, shipment=shipment, error=None if shipment else "No matching Shipment")
	return {"success": True}


def refuse(raw: bytes, status_code: int, reason: str) -> dict:
	frappe.local.response["http_status_code"] = status_code
	log_webhook(raw, status_code, error=reason)
	return {"success": False}


def is_valid_signature(raw: bytes, header: str | None, secret: str) -> bool:
	"""EasyPost signs the raw body with HMAC-SHA256. The key is the secret in NFKD form."""
	key = unicodedata.normalize("NFKD", secret).encode()
	expected = SIGNATURE_PREFIX + hmac.new(key, raw, hashlib.sha256).hexdigest()
	return hmac.compare_digest(expected, header or "")


def find_shipment(tracker: dict) -> str | None:
	"""The booked EasyPost Shipment of a tracker. A one-parcel Shipment stores the EasyPost shipment id.
	A multi-parcel Shipment stores the order id, so it is found by the tracking code instead."""
	if not isinstance(tracker, dict):
		return None
	filters = {"docstatus": 1, "service_provider": EASYPOST_PROVIDER}

	shipment_id = tracker.get("shipment_id")
	if isinstance(shipment_id, str) and EASYPOST_ID.fullmatch(shipment_id):
		if name := frappe.db.get_value("Shipment", {**filters, "shipment_id": shipment_id}):
			return name

	code = tracker.get("tracking_code")
	if not (isinstance(code, str) and TRACKING_CODE.fullmatch(code)):
		return None
	# awb_number lists the codes of all parcels, "TRK1, TRK2". LIKE also finds TRK12, so check exactly.
	candidates = frappe.get_all(
		"Shipment", filters={**filters, "awb_number": ["like", f"%{code}%"]}, fields=["name", "awb_number"]
	)
	return next((row.name for row in candidates if code in (row.awb_number or "").split(", ")), None)


def queue_refresh(shipment: str):
	# One job per Shipment at a time. EasyPost can send several events for one parcel.
	frappe.enqueue(
		"easypost_shipping.easypost_shipping.webhook.refresh_tracking",
		queue="short",
		job_id=f"easypost-tracking-{shipment}",
		deduplicate=True,
		enqueue_after_commit=True,
		shipment=shipment,
	)


def refresh_tracking(shipment: str):
	"""Worker job. Read the tracking from EasyPost and write it to the Shipment and its Delivery Notes."""
	from easypost_shipping.easypost_shipping.shipping import track_shipment

	track_shipment(frappe.get_doc("Shipment", shipment))
