# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The shipping charge of an order, and its share on each invoice and Delivery Note.

On when EasyPost Settings > Add Shipping Charges is ticked. The charge is one "Actual" row of Sales Taxes and
Charges on the Shipping Charge Account of the settings. Use the Shipping Account Head of TaxJar there, so that
TaxJar takes the row as shipping.

Estimate Shipping on a draft Sales Order sets the charge: the rate of the carrier plus the Shipping Markup, as the
user confirms it. That is the shipping that the customer agreed to.

ERPNext copies the whole row to each Delivery Note and invoice made from the Sales Order, so a split order would
be charged more than once. So each one gets its share instead, by Split Shipping Charge:
- Prorate: the part of the order that it bills, by weight (by value when an item of the order has no weight). The
  one that completes the order gets what is left, so the shares add up to the agreed charge.
- Full on First Invoice: the first one gets the whole charge, and the next ones get what is left.

The submitted Sales Invoices of the order are the record of what was charged: each one keeps its share of each
Sales Order in `shipping_split`, also an invoice made from a Delivery Note. A Delivery Note gets its share in the
same way, counted on the other Delivery Notes. It shows the shipping of the delivery, and posts nothing.

The share is worked out on each save of a draft, and again at submit, so that a document submitted after another
one gets the right share. A charge that somebody typed on a draft is kept. A return gives back no shipping, or,
with Credit Shipping on Returns, a credit note gives back the part of the returned items.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt

# A share is a part of the order, worked out on weights or values with decimals.
COMPLETE = 1 - 1e-9
ITEM_TABLES = {"Delivery Note": "Delivery Note Item", "Sales Invoice": "Sales Invoice Item"}
FULL_ON_FIRST = "Full on First Invoice"


def get_settings():
	"""The EasyPost Settings when shipping charges are on, else None."""
	settings = frappe.get_cached_doc("EasyPost Settings")
	if settings.add_shipping_charges and settings.shipping_charge_account:
		return settings
	return None


def get_charge(rate: float, settings) -> float:
	"""The rate of the carrier plus the Shipping Markup."""
	return flt(flt(rate) * (1 + flt(settings.shipping_markup_percent) / 100), 2)


def split_shipping(doc, method=None):
	"""Delivery Note and Sales Invoice before_validate hook. Set the share of the shipping of the order.

	before_validate, so that ERPNext adds up the totals, and TaxJar taxes the invoice, after the share is set.
	Frappe runs it on the save of a draft and at submit.
	"""
	settings = get_settings()
	if not settings or not is_being_saved(doc):
		return

	account = settings.shipping_charge_account
	lines = get_order_lines(doc)
	if is_typed(doc, account):
		return

	if doc.get("is_return") and (not lines or not gives_credit(doc, settings)):
		# ERPNext copies the shipping of the original as a credit. Remove it; a credit that is typed stays.
		set_shipping_row(doc, account, 0, None)
		set_split(doc, {}, 0)
		return

	if not lines:
		return

	get = get_credit if doc.get("is_return") else get_share
	shares = {}
	for sales_order, order_lines in lines.items():
		share = get(doc, sales_order, order_lines, account, settings)
		if share is not None:
			shares[sales_order] = share
	if not shares:
		return

	amount = flt(sum(shares.values()), 2)
	if flt(get_shipping_amount(doc, account), 2) != amount:
		frappe.msgprint(
			_("Shipping set to {0}, the share of this document in the shipping of {1}.").format(
				frappe.format_value(amount, {"fieldtype": "Currency"}), ", ".join(shares)
			),
			indicator="blue",
			alert=True,
		)

	set_shipping_row(doc, account, amount, _("Shipping"))
	set_split(doc, shares, amount)


def is_being_saved(doc) -> bool:
	"""A draft that is saved, or a document that is submitted. A submitted one keeps its share."""
	return doc.docstatus == 0 or (doc.docstatus == 1 and getattr(doc, "_action", None) == "submit")


def gives_credit(doc, settings) -> bool:
	"""A credit note gives back shipping only with Credit Shipping on Returns. A returned delivery never does."""
	return doc.doctype == "Sales Invoice" and bool(settings.get("credit_shipping_on_returns"))


def set_split(doc, shares: dict, amount: float):
	"""Keep what the app set, so that a later change is seen as typed. {} on a return that gives nothing back."""
	doc.shipping_split = json.dumps(shares)
	doc.shipping_split_amount = amount


def get_order_lines(doc) -> dict[str, list]:
	"""The rows of the document that come from a Sales Order, by Sales Order.

	The rows of an invoice made from a Delivery Note keep their Sales Order, so they count like the others.
	"""
	order_field = "against_sales_order" if doc.doctype == "Delivery Note" else "sales_order"
	lines = {}
	for row in doc.items:
		if row.get(order_field) and row.get("so_detail"):
			lines.setdefault(row.get(order_field), []).append(row)
	return lines


def is_typed(doc, account: str) -> bool:
	"""Whether somebody changed the shipping after the app set it. A typed amount is kept."""
	if not doc.get("shipping_split"):
		return False
	return flt(get_shipping_amount(doc, account), 2) != flt(doc.get("shipping_split_amount"), 2)


def get_share(doc, sales_order: str, lines: list, account: str, settings) -> float | None:
	"""The share of this document in the shipping of one Sales Order. None when the order has no shipping."""
	agreed = get_order_shipping(sales_order, account)
	if not agreed:
		return None

	left = flt(max(agreed - get_charged(doc, sales_order, account), 0), 2)
	if settings.get("shipping_split_method") == FULL_ON_FIRST:
		return left

	units = get_unit_basis(sales_order)
	whole = sum(unit * qty for unit, qty in units.values())
	if not whole:
		return None

	this = get_units(units, lines)
	done = sum(
		units[detail][0] * qty for detail, qty in get_done_qty(doc, list(units)).items() if detail in units
	)
	if done + this >= whole * COMPLETE:
		return left
	return min(flt(agreed * this / whole, 2), left)


def get_credit(doc, sales_order: str, lines: list, account: str, settings) -> float | None:
	"""The shipping that a credit note gives back for one Sales Order: a negative amount, or None.

	The part of the returned items, by the same weight or value as the split. Never more than the invoices of the
	order charged, less what other credit notes gave back.
	"""
	agreed = get_order_shipping(sales_order, account)
	units = get_unit_basis(sales_order)
	whole = sum(unit * qty for unit, qty in units.values())
	if not agreed or not whole:
		return None

	returned = abs(get_units(units, lines))
	charged = max(get_charged(doc, sales_order, account), 0)
	return -min(flt(agreed * returned / whole, 2), flt(charged, 2))


def get_units(units: dict, lines: list) -> float:
	return sum(units[row.so_detail][0] * flt(row.qty) for row in lines if row.so_detail in units)


def get_order_shipping(sales_order: str, account: str) -> float:
	return get_charged_amount("Sales Order", sales_order, account)


def get_unit_basis(sales_order: str) -> dict[str, tuple[float, float]]:
	"""(the weight, else the value, of one unit; the ordered qty) of each item row of the Sales Order.

	Weight, when every row of the order has one. Otherwise value, so that each row counts.
	"""
	rows = frappe.get_all(
		"Sales Order Item",
		filters={"parent": sales_order, "parenttype": "Sales Order"},
		fields=["name", "qty", "total_weight", "base_net_amount"],
	)
	by_weight = all(flt(row.total_weight) > 0 for row in rows)
	units = {}
	for row in rows:
		if not flt(row.qty):
			continue
		total = flt(row.total_weight) if by_weight else flt(row.base_net_amount)
		units[row.name] = (total / flt(row.qty), flt(row.qty))
	return units


def get_done_qty(doc, so_details: list[str]) -> dict[str, float]:
	"""The qty of each Sales Order row on the other submitted documents of this kind. A return is negative."""
	if not so_details:
		return {}

	rows = frappe.get_all(
		ITEM_TABLES[doc.doctype],
		filters={"so_detail": ["in", so_details], "docstatus": 1, "parent": ["!=", doc.name or ""]},
		fields=["so_detail", "qty"],
	)
	done = {}
	for row in rows:
		done[row.so_detail] = done.get(row.so_detail, 0) + flt(row.qty)
	return done


def get_charged(doc, sales_order: str, account: str) -> float:
	"""The shipping of this Sales Order on the other submitted documents of this kind, less the credits.

	A document keeps the share of each Sales Order that it had. When somebody typed another total, the shares
	are scaled to it. A credit note that gave shipping back has a negative share.
	"""
	others = frappe.get_all(
		doc.doctype,
		filters={
			"docstatus": 1,
			"name": ["!=", doc.name or ""],
			"shipping_split": ["like", f'%"{sales_order}"%'],
		},
		fields=["name", "shipping_split", "shipping_split_amount"],
	)
	charged = 0
	for other in others:
		share = flt(json.loads(other.shipping_split).get(sales_order))
		set_amount = flt(other.shipping_split_amount)
		if set_amount:
			share *= get_charged_amount(doc.doctype, other.name, account) / set_amount
		charged += share
	return charged


def get_charged_amount(doctype: str, name: str, account: str) -> float:
	"""The shipping on the rows of a saved document."""
	amounts = frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parenttype": doctype, "parent": name, "account_head": account},
		pluck="tax_amount",
	)
	return sum(flt(amount) for amount in amounts)


def get_shipping_amount(doc, account: str) -> float:
	return sum(flt(row.tax_amount) for row in doc.get("taxes") or [] if row.account_head == account)


def set_shipping_row(doc, account: str, amount: float, description: str | None):
	"""Keep one shipping row with this amount. No amount removes the shipping rows. A credit is negative."""
	rows = [row for row in doc.get("taxes") or [] if row.account_head == account]
	if not amount:
		for row in rows:
			doc.remove(row)
		return

	if not rows:
		doc.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": account,
				"description": description or account,
				"tax_amount": amount,
				"cost_center": frappe.get_cached_value("Company", doc.company, "cost_center"),
			},
		)
		return

	rows[0].charge_type = "Actual"
	rows[0].tax_amount = amount
	for row in rows[1:]:
		doc.remove(row)
