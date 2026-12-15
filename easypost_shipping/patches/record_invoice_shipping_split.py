import json

import frappe
from frappe.utils import flt

from easypost_shipping.easypost_shipping.shipping_charges import (
	get_charged_amount,
	get_order_shipping,
	get_unit_basis,
)


def execute():
	"""Record the shipping split on the submitted invoices that charged shipping without one.

	An invoice made from a Delivery Note did not record its split, so a later invoice of the same Sales Order did
	not see that shipping as charged, and charged it again. The split of each invoice is its shipping, shared over
	its Sales Orders by the weight (else the value) of the rows that it billed. It can run twice.
	"""
	account = frappe.db.get_single_value("EasyPost Settings", "shipping_charge_account")
	if not account:
		return

	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"docstatus": 1, "is_return": 0, "shipping_split": ["is", "not set"]},
		pluck="name",
	)
	for name in invoices:
		amount = flt(get_charged_amount("Sales Invoice", name, account), 2)
		shares = get_shares(name, amount, account) if amount else None
		if shares:
			frappe.db.set_value(
				"Sales Invoice",
				name,
				{"shipping_split": json.dumps(shares), "shipping_split_amount": amount},
				update_modified=False,
			)


def get_shares(invoice: str, amount: float, account: str) -> dict[str, float]:
	"""The shipping of the invoice by Sales Order, for the orders that have a shipping charge."""
	rows = frappe.get_all(
		"Sales Invoice Item",
		filters={
			"parent": invoice,
			"parenttype": "Sales Invoice",
			"sales_order": ["is", "set"],
			"so_detail": ["is", "set"],
		},
		fields=["sales_order", "so_detail", "qty"],
	)
	weights = {}
	for sales_order in {row.sales_order for row in rows}:
		if not get_order_shipping(sales_order, account):
			continue
		units = get_unit_basis(sales_order)
		billed = [row for row in rows if row.sales_order == sales_order and row.so_detail in units]
		weights[sales_order] = sum(units[row.so_detail][0] * flt(row.qty) for row in billed)
	if not weights:
		return {}

	total = sum(weights.values())
	orders = sorted(weights)
	shares, given = {}, 0
	for sales_order in orders[:-1]:
		share = flt(amount * weights[sales_order] / total, 2) if total else flt(amount / len(orders), 2)
		shares[sales_order] = share
		given += share
	shares[orders[-1]] = flt(amount - given, 2)  # the last gets what is left, so the shares add up
	return shares
