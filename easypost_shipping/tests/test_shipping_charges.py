# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return as make_credit_note
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice as make_invoice_from_note
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, today

from easypost_shipping.easypost_shipping import estimates, shipping_charges
from easypost_shipping.patches import record_invoice_shipping_split
from easypost_shipping.tests.delivery_notes import COMPANY, ITEM, WAREHOUSE, make_customer, make_item


def shipping_of(doc, account: str) -> float:
	return sum(row.tax_amount for row in doc.taxes if row.account_head == account)


class TestShippingCharges(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_shipping_charges_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_shipping_charges_test")
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		frappe.clear_messages()

		self.account = frappe.db.get_value(
			"Account", {"company": COMPANY, "is_group": 0, "root_type": "Income"}, "name"
		)
		self.turn_on()
		# The Delivery Notes are submitted. The test item needs stock and a valuation rate, as on a real site.
		frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1)
		make_item(weight_per_unit=2, weight_uom="Pound")
		frappe.db.set_value("Item", ITEM, "valuation_rate", 50)
		frappe.clear_document_cache("Item", ITEM)

	def turn_on(self, on: int = 1, method: str = "Prorate", credit_returns: int = 0):
		frappe.db.set_single_value(
			"EasyPost Settings",
			{
				"add_shipping_charges": on,
				"shipping_markup_percent": 25,
				"shipping_charge_account": self.account,
				"shipping_split_method": method,
				"credit_shipping_on_returns": credit_returns,
			},
		)
		frappe.clear_document_cache("EasyPost Settings")

	def make_order(self, rates=(100, 300), shipping: float = 10):
		"""A submitted Sales Order with one unit for each rate, and its shipping charge."""
		order = frappe.get_doc(
			doctype="Sales Order",
			company=COMPANY,
			customer=make_customer(),
			transaction_date=today(),
			delivery_date=add_days(today(), 3),
			set_warehouse=WAREHOUSE,
			items=[{"item_code": ITEM, "qty": 1, "rate": rate, "warehouse": WAREHOUSE} for rate in rates],
			taxes=[
				{
					"charge_type": "Actual",
					"account_head": self.account,
					"description": "Shipping",
					"tax_amount": shipping,
				}
			],
		).insert()
		order.submit()
		return order

	def deliver(self, order, rows: list[int] | None = None, submit: bool = True):
		"""A Delivery Note of the given item rows of the order (all that is left when None)."""
		note = make_delivery_note(order.name)
		if rows is not None:
			note.items = [item for item in note.items if item.idx - 1 in rows]
		note.insert()
		if submit:
			note.submit()
		return note

	def test_it_does_nothing_while_the_setting_is_off(self):
		self.turn_on(0)
		order = self.make_order()

		self.assertEqual(shipping_of(self.deliver(order, [0]), self.account), 10)

	def test_split_by_weight_and_the_last_delivery_gets_what_is_left(self):
		order = self.make_order(rates=(100, 300))  # the same weight, so half each by weight

		first = self.deliver(order, [0])
		second = self.deliver(order)

		self.assertEqual(shipping_of(first, self.account), 5)
		self.assertEqual(shipping_of(second, self.account), 5)
		self.assertEqual(second.shipping_split_amount, 5)

	def test_split_by_value_when_an_item_has_no_weight(self):
		make_item(weight_per_unit=0, weight_uom=None)
		order = self.make_order(rates=(100, 300))

		first = self.deliver(order, [0])
		second = self.deliver(order)

		self.assertEqual(shipping_of(first, self.account), 2.5)
		self.assertEqual(shipping_of(second, self.account), 7.5)

	def test_the_shares_add_up_to_the_agreed_charge_with_odd_cents(self):
		order = self.make_order(rates=(100, 100, 100), shipping=10)

		notes = [self.deliver(order, [0]), self.deliver(order, [1]), self.deliver(order)]

		self.assertEqual([shipping_of(note, self.account) for note in notes], [3.33, 3.33, 3.34])

	def test_one_delivery_of_everything_keeps_the_whole_charge(self):
		order = self.make_order()

		self.assertEqual(shipping_of(self.deliver(order), self.account), 10)

	def test_a_charge_that_was_typed_is_kept_and_counts_for_the_next_delivery(self):
		order = self.make_order(rates=(100, 300))
		first = self.deliver(order, [0], submit=False)
		for row in first.taxes:
			if row.account_head == self.account:
				row.tax_amount = 8
		first.save()
		first.submit()

		second = self.deliver(order)

		self.assertEqual(shipping_of(first, self.account), 8)
		self.assertEqual(shipping_of(second, self.account), 2)

	def test_a_cancelled_delivery_frees_its_share(self):
		order = self.make_order(rates=(100, 300))
		first = self.deliver(order, [0])
		first.cancel()

		again = self.deliver(order, [0])

		self.assertEqual(shipping_of(again, self.account), 5)

	def test_a_return_gets_no_shipping(self):
		order = self.make_order()
		note = self.deliver(order)

		returned = make_sales_return(note.name)
		returned.insert()

		self.assertEqual(shipping_of(returned, self.account), 0)

	def test_an_invoice_of_a_delivery_note_keeps_its_share(self):
		order = self.make_order(rates=(100, 300))
		first = self.deliver(order, [0])

		invoice = make_invoice_from_note(first.name)
		invoice.insert()

		self.assertEqual(shipping_of(invoice, self.account), 5)

	def test_invoices_made_from_the_order_are_split_too(self):
		order = self.make_order(rates=(100, 300))
		first = make_sales_invoice(order.name)
		first.items = first.items[:1]
		first.insert()
		first.submit()

		second = make_sales_invoice(order.name)
		second.insert()

		self.assertEqual(shipping_of(first, self.account), 5)
		self.assertEqual(shipping_of(second, self.account), 5)

	def test_the_charge_is_the_rate_plus_the_markup(self):
		settings = shipping_charges.get_settings()

		self.assertEqual(shipping_charges.get_charge(12.52, settings), 15.65)

	def test_the_estimate_offers_the_charge_only_on_a_draft_order(self):
		draft = frappe._dict(docstatus=0)
		prices = [{"total_price": 10.0}]

		estimates.add_shipping_charges(prices, draft)
		self.assertEqual(
			prices[0],
			{
				"total_price": 10.0,
				"shipping_charge": 12.5,
				"shipping_markup": 25,
				"shipping_charge_account": self.account,
			},
		)

		submitted = [{"total_price": 10.0}]
		estimates.add_shipping_charges(submitted, frappe._dict(docstatus=1))
		self.assertEqual(submitted, [{"total_price": 10.0}])

		self.turn_on(0)
		off = [{"total_price": 10.0}]
		estimates.add_shipping_charges(off, draft)
		self.assertEqual(off, [{"total_price": 10.0}])

	def test_an_invoice_from_the_order_after_an_invoice_from_a_delivery_note_charges_only_the_rest(self):
		order = self.make_order(rates=(100, 300), shipping=10)
		note = self.deliver(order, [0])
		from_note = make_invoice_from_note(note.name)
		from_note.insert()
		from_note.submit()

		rest = make_sales_invoice(order.name)  # only the row that is not billed yet
		rest.insert()

		self.assertEqual(shipping_of(from_note, self.account), 5)
		self.assertEqual(shipping_of(rest, self.account), 5, "the order's shipping is 10 in all")

	def test_a_draft_saved_before_an_earlier_delivery_is_submitted_still_gets_what_is_left(self):
		order = self.make_order(rates=(100, 300), shipping=10)
		first = self.deliver(order, [0], submit=False)
		for row in first.taxes:
			if row.account_head == self.account:
				row.tax_amount = 8
		first.save()
		second = self.deliver(order, [1], submit=False)  # saved while the first is still a draft

		first.submit()
		second.reload()
		second.submit()

		self.assertEqual(shipping_of(first, self.account), 8)
		self.assertEqual(shipping_of(second, self.account), 2, "the order's shipping is 10 in all")

	def invoice(self, order, rows: list[int] | None = None, submit: bool = True):
		"""An invoice made straight from the order, of the given item rows (all that is left when None)."""
		invoice = make_sales_invoice(order.name)
		if rows is not None:
			invoice.items = [item for item in invoice.items if item.idx - 1 in rows]
		invoice.insert()
		if submit:
			invoice.submit()
		return invoice

	def credit(self, invoice, rows: list[int] | None = None):
		"""A credit note of the given item rows of a submitted invoice."""
		note = make_credit_note(invoice.name)
		if rows is not None:
			note.items = [item for item in note.items if item.idx - 1 in rows]
		note.insert()
		return note

	def test_full_on_first_invoice_charges_the_first_one_and_nothing_after(self):
		self.turn_on(method="Full on First Invoice")
		order = self.make_order(rates=(100, 300), shipping=10)

		first = self.invoice(order, [0])
		second = self.invoice(order)

		self.assertEqual(shipping_of(first, self.account), 10)
		self.assertEqual(shipping_of(second, self.account), 0)

	def test_full_on_first_invoice_gives_the_next_one_what_a_typed_first_one_left(self):
		self.turn_on(method="Full on First Invoice")
		order = self.make_order(rates=(100, 300), shipping=10)
		first = self.invoice(order, [0], submit=False)
		for row in first.taxes:
			if row.account_head == self.account:
				row.tax_amount = 6
		first.save()
		first.submit()

		self.assertEqual(shipping_of(self.invoice(order), self.account), 4)

	def test_a_blank_method_is_prorate(self):
		self.turn_on(method="")
		order = self.make_order(rates=(100, 300), shipping=10)

		self.assertEqual(shipping_of(self.invoice(order, [0]), self.account), 5)

	def test_an_invoice_from_a_delivery_note_records_its_split(self):
		order = self.make_order(rates=(100, 300), shipping=10)
		invoice = make_invoice_from_note(self.deliver(order, [0]).name)
		invoice.insert()

		self.assertEqual(frappe.parse_json(invoice.shipping_split), {order.name: 5})

	def test_a_credit_note_gives_back_no_shipping_while_the_setting_is_off(self):
		order = self.make_order(rates=(100, 300), shipping=10)
		invoice = self.invoice(order)

		credit = self.credit(invoice, [0])

		self.assertEqual(shipping_of(credit, self.account), 0)

	def test_a_credit_that_is_typed_on_a_return_stays(self):
		order = self.make_order(rates=(100, 300), shipping=10)
		credit = self.credit(self.invoice(order), [0])
		credit.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": self.account,
				"description": "Shipping",
				"tax_amount": -3,
			},
		)
		credit.save()

		self.assertEqual(shipping_of(credit, self.account), -3)

	def test_a_credit_note_gives_back_the_shipping_of_the_returned_items_with_the_setting(self):
		self.turn_on(credit_returns=1)
		order = self.make_order(rates=(100, 300), shipping=10)
		invoice = self.invoice(order)

		credit = self.credit(invoice, [0])
		credit.submit()

		self.assertEqual(shipping_of(credit, self.account), -5)
		self.assertEqual(frappe.parse_json(credit.shipping_split), {order.name: -5})

	def test_a_credit_never_gives_back_more_than_was_charged(self):
		self.turn_on(credit_returns=1)
		order = self.make_order(rates=(100, 300), shipping=10)
		first = self.invoice(order, [0], submit=False)
		for row in first.taxes:
			if row.account_head == self.account:
				row.tax_amount = 2
		first.save()
		first.submit()

		self.assertEqual(shipping_of(self.credit(first, [0]), self.account), -2)

	def test_the_patch_records_the_split_of_old_invoices_from_a_delivery_note(self):
		order = self.make_order(rates=(100, 300), shipping=10)
		old = make_invoice_from_note(self.deliver(order, [0]).name)
		old.insert()
		old.submit()
		frappe.db.set_value(  # as an invoice of a Delivery Note was saved before the fix
			"Sales Invoice", old.name, {"shipping_split": None, "shipping_split_amount": 0}
		)

		record_invoice_shipping_split.execute()
		record_invoice_shipping_split.execute()

		self.assertEqual(
			frappe.parse_json(frappe.db.get_value("Sales Invoice", old.name, "shipping_split")),
			{order.name: 5},
		)
		self.assertEqual(shipping_of(self.invoice(order), self.account), 5)
