from unittest.mock import MagicMock, patch

import requests

REQUESTS_TARGET = "easypost_shipping.easypost_shipping.easypost_client.requests.request"


def mock_response(status_code: int = 200, payload: dict | None = None) -> MagicMock:
	response = MagicMock(status_code=status_code)
	response.json.return_value = payload or {}
	if status_code >= 400:
		response.raise_for_status.side_effect = requests.HTTPError(response=response)
	return response


def patch_easypost(*responses):
	"""Patch EasyPost HTTP calls; each call returns the next response, or the only one given."""
	if len(responses) == 1:
		return patch(REQUESTS_TARGET, return_value=responses[0])
	return patch(REQUESTS_TARGET, side_effect=list(responses))


def make_rates_current(shipment_doc):
	"""Save the fingerprint that Compare Rates saves, for a test that books without comparing rates first."""
	import frappe

	from easypost_shipping.easypost_shipping import payloads, shipping
	from easypost_shipping.easypost_shipping.customer_accounts import get_billing_plan

	settings = frappe.get_cached_doc("EasyPost Settings")
	plan = get_billing_plan(shipment_doc)
	fingerprint = payloads.get_rate_fingerprint(
		*shipping.get_rate_request(shipment_doc, settings), plan.payment
	)
	shipment_doc.db_set("rates_fingerprint", fingerprint, update_modified=False)


def enable_easypost(**values):
	"""Turn EasyPost on in the settings, with a test key. The test rolls the change back."""
	import frappe

	with patch_easypost(mock_response(200)):
		settings = frappe.get_single("EasyPost Settings")
		settings.update(
			{
				"enabled": 1,
				"use_test_environment": 1,
				"test_api_key": "EZTK_test",
				"parcel_weight_uom": "Kg",
				"parcel_length_uom": "Centimeter",
				"label_size": "4x6",
				**values,
			}
		)
		settings.save()
