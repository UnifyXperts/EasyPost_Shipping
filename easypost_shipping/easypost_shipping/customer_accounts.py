# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""Who pays for the label of a Shipment: the company, or the customer's carrier account.

A Sales Order, Delivery Note or Shipment can name a Customer Shipping Account. EasyPost then bills the
shipping to that account (`payment` option, bill receiver). The label is still made on your carrier
account. EasyPost bills the sender when a carrier cannot bill the receiver, and it does not say so.
So the app bills a customer only for a carrier that is allowed and has an account of your own. In every
other case it blocks the label, or asks for a confirmation, as set in EasyPost Settings.
"""

from dataclasses import dataclass

import frappe
from frappe import _
from frappe.utils import escape_html

# Values of the bill_shipping_to field.
COMPANY_ACCOUNT = "Our Account"
CUSTOMER_ACCOUNT = "Customer Account"

# What the app does with a Shipment.
MODE_COMPANY = "company"  # your account pays, as for any other customer
MODE_CUSTOMER = "customer"  # EasyPost bills the customer's account
MODE_BLOCKED = "blocked"  # the customer pays, the app cannot bill them, and the label is refused
MODE_CONFIRM = "confirm"  # the same, but the user may buy on your account after a confirmation


@dataclass
class BillingPlan:
	mode: str
	message: str = ""
	account: "frappe.model.document.Document | None" = None

	@property
	def payment(self) -> dict | None:
		"""The EasyPost payment option. None when the sender pays."""
		return self.account.get_payment_option() if self.mode == MODE_CUSTOMER else None

	def billed_to(self, user: str) -> str:
		if self.mode == MODE_CUSTOMER:
			return _("Customer account: {0} ending {1}").format(
				self.account.carrier, self.account.last_digits
			)
		if self.mode == MODE_CONFIRM:
			return _("Company account, confirmed by {0}").format(user)
		return _("Company account")


def get_billing_plan(doc) -> BillingPlan:
	"""The plan for a submitted Shipment. Throws when its Customer Shipping Account cannot be used."""
	if doc.get("bill_shipping_to") != CUSTOMER_ACCOUNT:
		return BillingPlan(MODE_COMPANY)

	account = get_account(doc)
	check_service_matches(doc, account)
	intro = _("{0} pays for this shipment with their {1} account ending {2}.").format(
		frappe.db.get_value("Customer", account.customer, "customer_name"),
		account.carrier,
		account.last_digits,
	)

	reason = get_refusal_reason(account)
	if not reason:
		return BillingPlan(MODE_CUSTOMER, f"{intro} {_('The label is billed to this account.')}", account)

	company_pays = _("A label bought here is billed to your company.")
	if frappe.get_cached_doc("EasyPost Settings").blocks_unbillable_accounts():
		elsewhere = _("Make the label on the carrier site. Then click Tools > Add Label Made Elsewhere.")
		return BillingPlan(MODE_BLOCKED, f"{intro} {reason} {company_pays} {elsewhere}", account)

	return BillingPlan(MODE_CONFIRM, f"{intro} {reason} {company_pays}", account)


def check_can_buy(plan: BillingPlan, carrier: str, confirmed: bool):
	"""Stop a purchase that would bill the wrong party."""
	if plan.mode == MODE_BLOCKED:
		frappe.throw(escape_html(plan.message), title=_("Customer Pays for Shipping"))

	if plan.mode == MODE_CONFIRM and not confirmed:
		frappe.throw(
			escape_html(f"{plan.message} {_('Confirm to buy this label on your account.')}"),
			title=_("Customer Pays for Shipping"),
		)

	if plan.mode == MODE_CUSTOMER and carrier.lower() != plan.account.carrier.lower():
		frappe.throw(
			_("The customer's account is for {0}. Choose a {0} service.").format(
				escape_html(plan.account.carrier)
			),
			title=_("Wrong Carrier"),
		)


def get_refusal_reason(account) -> str | None:
	"""Why the app cannot bill this account, or None when it can."""
	settings = frappe.get_cached_doc("EasyPost Settings")
	if not settings.bill_customer_accounts:
		return _("Billing customer accounts is off in EasyPost Settings.")

	if not frappe.db.get_value("Parcel Service", account.carrier, "receiver_billing"):
		return _("{0} does not bill customer accounts. Tick it in Parcel Service {0}.").format(
			account.carrier
		)

	if not settings.get_own_account_ids(account.carrier):
		return _("EasyPost has no account of your own for {0}. Click Sync Carrier Accounts.").format(
			account.carrier
		)

	return None


def get_account(doc):
	name = doc.get("customer_shipping_account")
	if not name:
		frappe.throw(_("Select a Customer Shipping Account."), title=_("Customer Account Missing"))

	account = frappe.get_doc("Customer Shipping Account", name)
	if account.disabled:
		frappe.throw(_("Customer Shipping Account {0} is disabled.").format(escape_html(name)))
	if account.customer != get_customer(doc):
		frappe.throw(
			_("Customer Shipping Account {0} belongs to {1}, not to {2}.").format(
				escape_html(name), escape_html(account.customer), escape_html(get_customer(doc) or "")
			)
		)
	return account


def check_service_matches(doc, account):
	"""A fixed Shipping Service must be a service of the carrier that the customer pays."""
	if not doc.get("shipping_service"):
		return

	carrier = frappe.db.get_value("Parcel Service Type", doc.shipping_service, "parcel_service")
	if carrier and carrier.lower() != account.carrier.lower():
		frappe.throw(
			_("Shipping Service {0} is for {1}, but the customer's account is for {2}.").format(
				escape_html(doc.shipping_service), escape_html(carrier), escape_html(account.carrier)
			),
			title=_("Wrong Carrier"),
		)


def validate_customer_account(doc, method=None):
	"""Validate hook of Sales Order, Delivery Note and Shipment."""
	if not doc.get("bill_shipping_to"):
		set_default_account(doc)

	if doc.get("bill_shipping_to") != CUSTOMER_ACCOUNT:
		doc.customer_shipping_account = None
		return

	check_service_matches(doc, get_account(doc))


def set_default_account(doc):
	"""Take the account of the first Delivery Note that has one, else the default of the customer.

	It runs only while the user has not chosen, so a later choice of "Our Account" stays.
	"""
	for name in get_delivery_notes(doc):
		values = frappe.db.get_value(
			"Delivery Note", name, ["bill_shipping_to", "customer_shipping_account"], as_dict=True
		)
		if values and values.bill_shipping_to == CUSTOMER_ACCOUNT:
			doc.bill_shipping_to, doc.customer_shipping_account = (
				CUSTOMER_ACCOUNT,
				values.customer_shipping_account,
			)
			return

	account = get_default_account_name(get_customer(doc))
	doc.bill_shipping_to = CUSTOMER_ACCOUNT if account else COMPANY_ACCOUNT
	doc.customer_shipping_account = account


@frappe.whitelist(methods=["GET", "POST"])
def get_billing_status(shipment: str) -> dict:
	"""For the Shipment form: the plan, as text and a mode."""
	shipment_doc = frappe.get_doc("Shipment", shipment)
	shipment_doc.check_permission("read")
	plan = get_billing_plan(shipment_doc)
	return {"mode": plan.mode, "message": plan.message}


@frappe.whitelist(methods=["GET", "POST"])
def get_default_account(customer: str) -> dict:
	"""For the Sales Order and Delivery Note forms: the fields to fill when the customer changes."""
	account = (
		get_default_account_name(customer) if frappe.has_permission("Customer Shipping Account") else None
	)
	return {
		"bill_shipping_to": CUSTOMER_ACCOUNT if account else COMPANY_ACCOUNT,
		"customer_shipping_account": account,
	}


def get_default_account_name(customer: str | None) -> str | None:
	if not customer:
		return None
	return frappe.db.get_value(
		"Customer Shipping Account", {"customer": customer, "is_default": 1, "disabled": 0}, "name"
	)


def get_customer(doc) -> str | None:
	return doc.get("customer") or doc.get("delivery_customer")


def get_delivery_notes(doc) -> list[str]:
	"""Delivery Notes of a Shipment. Other documents have none."""
	return [row.delivery_note for row in doc.get("shipment_delivery_note") or [] if row.delivery_note]
