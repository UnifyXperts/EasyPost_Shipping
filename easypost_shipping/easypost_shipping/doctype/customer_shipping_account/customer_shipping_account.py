# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document

DEFAULT_COUNTRY_CODE = "US"


class CustomerShippingAccount(Document):
	"""A carrier account of a customer, which pays for the shipping of their orders."""

	def validate(self):
		self.set_last_digits()
		self.set_title()

	def on_update(self):
		if self.is_default:
			# One default for each customer. set_value with a filter changes every other row.
			frappe.db.set_value(
				"Customer Shipping Account",
				{"customer": self.customer, "name": ["!=", self.name], "is_default": 1},
				"is_default",
				0,
			)

	def get_payment_option(self) -> dict:
		"""The EasyPost `payment` option that bills this account for the label."""
		return {
			"type": "RECEIVER",
			"account": self.get_password("account_number"),
			"postal_code": self.postal_code,
			"country": self.get_country_code(),
		}

	def get_country_code(self) -> str:
		code = frappe.db.get_value("Country", self.country, "code") if self.country else None
		return (code or DEFAULT_COUNTRY_CODE).upper()

	def set_last_digits(self):
		number = self.account_number
		# An unchanged password comes back from the form as stars. The stored number stays.
		if not number or set(number) == {"*"}:
			return

		number = re.sub(r"[\s-]", "", number)
		if not re.fullmatch(r"[A-Za-z0-9]{4,20}", number):
			frappe.throw(
				_("{0} must have 4 to 20 letters or digits.").format(frappe.bold(_("Account Number"))),
				title=_("Account Number Not Valid"),
			)
		self.account_number = number
		self.last_digits = number[-4:]

	def set_title(self):
		customer_name = frappe.db.get_value("Customer", self.customer, "customer_name")
		self.title = f"{customer_name} - {self.carrier} ****{self.last_digits}"
