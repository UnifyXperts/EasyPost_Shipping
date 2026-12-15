# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import time

import frappe
import requests
from frappe import _
from frappe.utils import escape_html
from frappe.utils.data import get_link_to_form
from requests.exceptions import HTTPError, RequestException

from easypost_shipping.easypost_shipping import payloads
from easypost_shipping.easypost_shipping.logs import log_api_call
from easypost_shipping.easypost_shipping.utils import show_error_alert

BASE_URL = "https://api.easypost.com/v2"
# (connect, read) in seconds. A web request must not hold a worker for a minute.
REQUEST_TIMEOUT = (5, 30)
# The size EasyPost uses when the settings have none: a 4x6 thermal label.
DEFAULT_LABEL_SIZE = "4x6"


def get_easypost_client(shipment: str | None = None) -> "EasyPostClient":
	"""`shipment` is the Shipment that the calls are for. The EasyPost Log links each call to it."""
	settings = frappe.get_cached_doc("EasyPost Settings")
	if not settings.enabled:
		link = get_link_to_form("EasyPost Settings", "EasyPost Settings", frappe.bold("EasyPost Settings"))
		frappe.throw(_("Please enable EasyPost Shipping in {0}").format(link), title=_("Mandatory"))

	return EasyPostClient(settings.get_api_key(), settings.label_size or DEFAULT_LABEL_SIZE, shipment)


class EasyPostClient:
	def __init__(self, api_key: str, label_size: str = DEFAULT_LABEL_SIZE, shipment: str | None = None):
		self.api_key = api_key
		self.label_size = label_size
		self.shipment = shipment

	def rate(
		self,
		reference: str,
		from_address: dict,
		to_address: dict,
		parcels: list[dict],
		account_ids: list[str],
		payment: dict | None = None,
		customs: dict | None = None,
		references: dict | None = None,
	):
		"""Create a rated EasyPost object and return it.

		One parcel uses the Shipments API. More parcels use the Orders API, which EasyPost
		keeps for multi-parcel shipping. The reference lets a later purchase check ownership.
		`payment` bills another account for the label. It goes on each shipment of an Order, because
		EasyPost does not say that Order options apply to them. `customs` is the customs_info of a military
		address, on the Shipment or the Order. `references` are the label options that print the PO and the
		reference. EasyPost prints them only when they are set here, at the rate step, and not at the purchase.
		"""
		# PNG, not PDF: FedEx makes PDF labels only on letter pages. labels.py builds the PDF.
		options = {"label_format": "PNG", "label_size": self.label_size, **(references or {})}
		common = {
			"reference": reference,
			"from_address": from_address,
			"to_address": to_address,
			"options": options,
		}
		if account_ids:
			common["carrier_accounts"] = account_ids
		if customs:
			common["customs_info"] = customs

		# Each shipment of an Order gets the options too, because EasyPost does not say that Order options apply.
		shipment_options = None
		if payment or references:
			shipment_options = {**options, **({"payment": payment} if payment else {})}
		if len(parcels) == 1:
			one = {**common, "options": shipment_options or options, "parcel": parcels[0]}
			endpoint, body = "shipments", {"shipment": one}
		else:
			shipments = [
				{"parcel": parcel, **({"options": shipment_options} if shipment_options else {})}
				for parcel in parcels
			]
			endpoint, body = "orders", {"order": {**common, "shipments": shipments}}

		try:
			easypost_object = self.request("POST", endpoint, json=body)
		except HTTPError as e:
			frappe.throw(get_api_error_message(e), title=_("EasyPost"))
		except RequestException:
			show_error_alert("fetching EasyPost rates")
			return None

		for message in easypost_object.get("messages") or []:
			frappe.msgprint(
				escape_html(f"{message.get('carrier')}: {message.get('message')}"),
				indicator="orange",
				alert=True,
			)
		return easypost_object

	def buy(
		self, reference: str, easypost_id: str, carrier: str, service: str, payment: dict | None = None
	) -> dict:
		"""Buy the chosen service for the object made for this Shipment.

		If it is already bought, record that purchase and do not buy again. This recovers a
		label that EasyPost charged for when the booking was not saved in ERPNext.
		`payment` is the payment option that the object must have, so that a rate made for another
		payer is not bought.
		"""
		easypost_object = self.get(easypost_id, throw=True)
		if easypost_object.get("reference") != reference:
			frappe.throw(
				_("EasyPost object {0} does not belong to Shipment {1}.").format(
					escape_html(easypost_id), reference
				)
			)

		if not payloads.is_bought(easypost_object):
			if not payloads.payment_matches(easypost_object, payment):
				frappe.throw(
					_("These rates were made for a different payer. Compare the rates again."),
					title=_("Rates Not Valid"),
				)
			easypost_object = self._buy(easypost_object, carrier, service)

		return payloads.get_booking(easypost_object)

	def get_label(self, easypost_id: str) -> list[str]:
		easypost_object = self.get(easypost_id)
		return payloads.get_label_urls(easypost_object) if easypost_object else []

	def get_tracking_data(self, easypost_id: str) -> dict | None:
		easypost_object = self.get(easypost_id)
		return payloads.get_tracking_data(easypost_object) if easypost_object else None

	def read(self, easypost_id: str) -> dict | None:
		"""The EasyPost object of a label, or None when EasyPost does not know it.

		It throws when EasyPost cannot be reached, so that the caller never decides on a guess.
		"""
		try:
			return self.request("GET", f"{get_endpoint(easypost_id)}/{easypost_id}")
		except HTTPError as e:
			if e.response.status_code == 404:
				return None
			frappe.throw(get_api_error_message(e), title=_("EasyPost"))
		except RequestException:
			frappe.throw(_("EasyPost did not answer. Try again later."), title=_("EasyPost"))

	def refund(self, shipment_id: str) -> dict:
		"""Ask EasyPost to refund the label of one parcel. The answer is the shipment, with its refund_status."""
		try:
			return self.request("POST", f"shipments/{shipment_id}/refund")
		except HTTPError as e:
			frappe.throw(get_api_error_message(e), title=_("EasyPost"))
		except RequestException:
			frappe.throw(_("EasyPost did not answer. Try again later."), title=_("EasyPost"))

	def create_tracker(self, tracking_code: str, carrier: str | None = None) -> dict:
		"""Make EasyPost track a label that was made outside ERPNext. Without a carrier, EasyPost finds it."""
		tracker = {"tracking_code": tracking_code, **({"carrier": carrier} if carrier else {})}
		try:
			return self.request("POST", "trackers", json={"tracker": tracker})
		except HTTPError as e:
			frappe.throw(get_api_error_message(e), title=_("EasyPost"))
		except RequestException:
			frappe.throw(_("EasyPost did not answer. Try again later."), title=_("EasyPost"))

	def get_carrier_accounts(self) -> list[dict]:
		try:
			return self.request("GET", "carrier_accounts")
		except HTTPError as e:
			frappe.throw(get_api_error_message(e), title=_("EasyPost"))
		except RequestException:
			frappe.throw(_("EasyPost did not answer. Try again later."), title=_("EasyPost"))

	def get_service_levels(self):
		"""The service levels of every carrier. It raises when EasyPost refuses or cannot be reached."""
		return self.request("GET", "metadata/carriers", params={"types": "service_levels"})

	def get(self, easypost_id: str, throw: bool = False) -> dict | None:
		try:
			return self.request("GET", f"{get_endpoint(easypost_id)}/{easypost_id}")
		except HTTPError as e:
			if throw:
				frappe.throw(get_api_error_message(e), title=_("EasyPost"))
			show_error_alert("reading the EasyPost shipment")
		except RequestException:
			if throw:
				frappe.throw(_("EasyPost did not answer. Try again later."), title=_("EasyPost"))
			show_error_alert("reading the EasyPost shipment")
		return None

	def _buy(self, easypost_object: dict, carrier: str, service: str) -> dict:
		easypost_id = easypost_object["id"]
		if easypost_id.startswith("shp_"):
			rate = payloads.find_rate(easypost_object, carrier, service)
			if not rate:
				frappe.throw(
					_("EasyPost does not offer {0} {1} for this shipment.").format(
						escape_html(carrier), escape_html(service)
					)
				)
			path, body = f"shipments/{easypost_id}/buy", {"rate": {"id": rate["id"]}}
		else:
			path, body = f"orders/{easypost_id}/buy", {"carrier": carrier, "service": service}

		try:
			return self.request("POST", path, json=body)
		except HTTPError as e:
			frappe.throw(get_api_error_message(e), title=_("EasyPost"))
		except RequestException:
			# The purchase can be complete even without an answer. Buying again records it.
			frappe.throw(
				_("EasyPost did not answer. Try again to check if the label was bought."), title=_("EasyPost")
			)

	def request(self, method: str, endpoint: str, json: dict | None = None, params: dict | None = None):
		"""Make a request to the EasyPost API. The API key selects test or production mode.

		Every call is logged in EasyPost Log. The key is in the auth header, so it never reaches the log.
		"""
		started, response, error = time.monotonic(), None, None
		try:
			response = requests.request(
				method,
				f"{BASE_URL}/{endpoint}",
				auth=(self.api_key, ""),
				json=json,
				params=params,
				timeout=REQUEST_TIMEOUT,
			)
			response.raise_for_status()
			return response.json()
		except RequestException as e:
			error = type(e).__name__
			raise
		finally:
			log_api_call(
				method,
				endpoint,
				json if json is not None else params,
				response,
				round((time.monotonic() - started) * 1000),
				shipment=self.shipment,
				error=error,
			)


GENERIC_REQUEST_ERROR = "The request could not be understood"


def get_endpoint(easypost_id: str) -> str:
	if easypost_id.startswith("trk_"):
		return "trackers"
	return "shipments" if easypost_id.startswith("shp_") else "orders"


def get_api_error_message(error: HTTPError) -> str:
	"""The reason from EasyPost, in words that a user can act on."""
	try:
		details = error.response.json().get("error") or {}
	except ValueError:
		return _("EasyPost returned HTTP {0}.").format(error.response.status_code)

	reasons = []
	for item in details.get("errors") or []:
		if not isinstance(item, dict) or not item.get("message"):
			continue
		# EasyPost sends the field as None for some errors.
		field = item.get("field")
		reasons.append(f"{field}: {item['message']}" if field and field != "None" else item["message"])

	if any("customs" in reason.lower() for reason in reasons):
		return get_customs_message(reasons)

	message = details.get("message") or _("EasyPost request failed")
	# "The request could not be understood by the server" says nothing. The reasons below it do.
	lines = ([] if reasons and message.startswith(GENERIC_REQUEST_ERROR) else [message]) + reasons
	return "<br>".join(escape_html(line) for line in lines)


def get_customs_message(reasons: list[str]) -> str:
	return _("EasyPost refused the customs details of this Shipment: {0}").format(
		"; ".join(escape_html(reason) for reason in reasons)
	)
