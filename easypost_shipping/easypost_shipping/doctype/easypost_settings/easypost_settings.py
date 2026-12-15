# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html, get_url
from requests.exceptions import HTTPError, RequestException

from easypost_shipping.easypost_shipping.easypost_client import EasyPostClient
from easypost_shipping.easypost_shipping.payloads import INCHES_PER, OUNCES_PER
from easypost_shipping.easypost_shipping.webhook import PATH as WEBHOOK_PATH
from easypost_shipping.install import set_parcel_units_note

# EasyPost marks an account that you brought with "carrier", and one that it provides with "easypost".
OWN_ACCOUNT = "carrier"


class EasyPostSettings(Document):
	def validate(self):
		# Check the key only when it can have changed, so other saves work while EasyPost is down.
		if self.enabled and self.key_changed():
			self.check_api_key()
		if self.default_pickup_contact and self.has_value_changed("default_pickup_contact"):
			self.check_default_pickup_contact()
		if self.send_tracking_emails and self.use_test_environment:
			frappe.msgprint(
				_("Tracking emails are not sent while Use Test Environment is on."),
				indicator="orange",
				alert=True,
			)

	def onload(self):
		self.webhook_url = get_url(WEBHOOK_PATH)

	def on_update(self):
		if self.has_value_changed("parcel_weight_uom") or self.has_value_changed("parcel_length_uom"):
			set_parcel_units_note(self)

	def key_changed(self) -> bool:
		return any(
			self.has_value_changed(fieldname)
			for fieldname in ("enabled", "use_test_environment", self.api_key_field())
		)

	def check_default_pickup_contact(self):
		"""The contact prints on the label request, so it needs the details that ERPNext asks of a user."""
		user = frappe.db.get_value(
			"User", self.default_pickup_contact, ["enabled", "email", "phone", "mobile_no"], as_dict=True
		)
		name = frappe.bold(escape_html(self.default_pickup_contact))
		if not user.enabled:
			frappe.throw(_("User {0} is disabled. Select an enabled user.").format(name))
		if not user.email:
			frappe.throw(_("User {0} has no Email. Add it on the User.").format(name))
		if not (user.phone or user.mobile_no):
			frappe.msgprint(
				_("User {0} has no Phone. Add it on the User, or on the pickup Address.").format(name),
				indicator="orange",
				alert=True,
			)

	def check_api_key(self):
		try:
			EasyPostClient(self.get_api_key()).request("GET", "addresses", params={"page_size": 1})
		except HTTPError as e:
			if e.response.status_code == 401:
				frappe.throw(_("Invalid EasyPost API Key"))
			frappe.throw(_("EasyPost returned HTTP {0}.").format(e.response.status_code))
		except RequestException:
			frappe.throw(_("EasyPost did not answer. Check the network connection and try again."))

	@frappe.whitelist()
	def sync_carrier_accounts(self):
		"""Add new EasyPost carrier accounts, drop removed ones, keep each row's Enabled flag."""
		self.check_permission("write")
		client = EasyPostClient(self.get_api_key())
		accounts = client.get_carrier_accounts()
		enabled = {row.carrier_account_id: row.enabled for row in self.carrier_accounts}

		self.carrier_accounts = []
		for account in accounts:
			carrier = account.get("readable") or account.get("type")
			self.append(
				"carrier_accounts",
				{
					"carrier_account_id": account["id"],
					"carrier": carrier,
					"description": account.get("description") or account.get("reference") or "",
					"billing_type": account.get("billing_type") or "",
					"enabled": enabled.get(account["id"], 1),
				},
			)
			make_parcel_service(carrier)

		self.save()
		self.add_services(client, accounts)
		return len(accounts)

	def add_services(self, client, accounts: list[dict]):
		"""Make the services of the synced carriers. A failure here does not undo the sync of the accounts."""
		from easypost_shipping.easypost_shipping.service_catalog import (
			add_carrier_services,
			get_carriers,
		)

		try:
			added = add_carrier_services(accounts, get_carriers(client.get_service_levels()))
		except RequestException:
			frappe.msgprint(
				_(
					"EasyPost did not give the services of the carriers. The services are added when Compare Rates quotes them."
				),
				indicator="orange",
				alert=True,
			)
			return

		if added:
			frappe.msgprint(
				_("{0} services added to Parcel Service Type.").format(added), indicator="green", alert=True
			)

	def get_api_key(self) -> str:
		return self.get_password(self.api_key_field())

	def api_key_field(self) -> str:
		return "test_api_key" if self.use_test_environment else "production_api_key"

	def get_account_ids(self, carrier: str | None = None) -> list[str]:
		"""Enabled carrier account ids, optionally for one carrier. Empty table means no limit."""
		return [
			row.carrier_account_id
			for row in self.carrier_accounts
			if row.enabled and (not carrier or (row.carrier or "").lower() == carrier.lower())
		]

	def get_own_account_ids(self, carrier: str) -> list[str]:
		"""Enabled accounts of the carrier that are yours. The accounts EasyPost provides cannot bill a customer."""
		return [
			row.carrier_account_id
			for row in self.carrier_accounts
			if row.enabled
			and row.billing_type == OWN_ACCOUNT
			and (row.carrier or "").lower() == carrier.lower()
		]

	def blocks_unbillable_accounts(self) -> bool:
		"""Block, the default, or Warn. A Single DocType gets no default on a site that has it already."""
		return (self.customer_account_fallback or "Block") == "Block"

	def get_unit_factors(self) -> tuple[float, float]:
		"""Ounces per parcel weight unit, inches per parcel length unit."""
		return (
			get_factor(self.parcel_weight_uom or "Pound", "Ounce", OUNCES_PER),
			get_factor(self.parcel_length_uom or "Inch", "Inch", INCHES_PER),
		)


def get_factor(uom: str, target: str, known: dict) -> float:
	if uom in known:
		return known[uom]

	value = frappe.db.get_value("UOM Conversion Factor", {"from_uom": uom, "to_uom": target}, "value")
	if value:
		return value
	value = frappe.db.get_value("UOM Conversion Factor", {"from_uom": target, "to_uom": uom}, "value")
	if value:
		return 1 / value
	frappe.throw(_("No UOM Conversion Factor from {0} to {1}.").format(uom, target))


def make_parcel_service(carrier: str):
	if carrier and not frappe.db.exists("Parcel Service", carrier):
		frappe.get_doc(doctype="Parcel Service", parcel_service_name=carrier).insert(ignore_permissions=True)
