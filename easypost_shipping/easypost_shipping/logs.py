# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""EasyPost Log rows for API calls and webhook events.

A failed call usually ends in frappe.throw, and Frappe then rolls back the request. A log row
written in that request would be lost, and failures are what the log is for. So each row is
written by a background job that is queued at once, outside the request transaction.
"""

import json

import frappe

MAX_BODY = 100_000  # characters per body. A large rates response is cut here.


def log_api_call(method: str, endpoint: str, request_body, response, duration_ms: int, **context):
	"""Log one call to the EasyPost API. `response` is None when EasyPost did not answer."""
	response_body = read_body(response) if response is not None else None
	write_log(
		direction="API Call",
		method=method,
		endpoint=endpoint,
		status_code=getattr(response, "status_code", None),
		duration_ms=duration_ms,
		request_body=request_body,
		response_body=response_body,
		easypost_id=context.get("easypost_id") or easypost_id_of(response_body),
		shipment=context.get("shipment"),
		error=context.get("error"),
	)


def log_webhook(
	raw: bytes, status_code: int, event=None, shipment: str | None = None, error: str | None = None
):
	"""Log one webhook call. A refused call keeps only its size, so a flood of fake calls stays small."""
	refused = status_code != 200
	write_log(
		direction="Webhook",
		method="POST",
		endpoint="webhook",
		status_code=status_code,
		request_body={"refused_body_bytes": len(raw)} if refused else event,
		easypost_id=(event or {}).get("id") if isinstance(event, dict) else None,
		shipment=shipment,
		error=error,
	)


def write_log(**fields):
	fields["request_body"] = to_text(redact_accounts(fields.get("request_body")))
	fields["response_body"] = to_text(redact_accounts(fields.get("response_body")))
	frappe.enqueue(
		"easypost_shipping.easypost_shipping.logs.insert_log",
		queue="short",
		enqueue_after_commit=False,
		now=frappe.in_test,
		fields=fields,
	)


def insert_log(fields: dict):
	"""Worker job. The Shipment link is not checked: the log must keep a row even for a deleted Shipment."""
	log = frappe.get_doc({"doctype": "EasyPost Log", **{k: v for k, v in fields.items() if v is not None}})
	log.flags.ignore_links = True
	log.insert(ignore_permissions=True)


def redact_accounts(body):
	"""Hide the account number of a payment option, wherever it is in the body.

	A customer pays with their own carrier account, and anyone who has the number can bill it. The log
	keeps the last four digits, so a call can still be found.
	"""
	if isinstance(body, list):
		return [redact_accounts(item) for item in body]
	if not isinstance(body, dict):
		return body

	return {
		key: redact_payment(value) if key == "payment" else redact_accounts(value)
		for key, value in body.items()
	}


def redact_payment(payment):
	account = str(payment.get("account") or "") if isinstance(payment, dict) else ""
	return {**payment, "account": f"****{account[-4:]}"} if account else payment


def read_body(response):
	try:
		return response.json()
	except ValueError:
		return response.text


def easypost_id_of(body) -> str | None:
	return body.get("id") if isinstance(body, dict) and isinstance(body.get("id"), str) else None


def to_text(body) -> str | None:
	if body is None:
		return None
	text = body if isinstance(body, str) else json.dumps(body, indent=1, default=str)
	return text if len(text) <= MAX_BODY else text[:MAX_BODY] + "\n... (cut, the body was longer)"
