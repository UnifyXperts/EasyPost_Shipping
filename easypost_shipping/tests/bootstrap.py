# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""Prepare a fresh site for the tests, as in CI. The before_tests hook of hooks.py calls it.

The tests use the company of the tests (delivery_notes.COMPANY) and what ERPNext makes with a company: its
warehouses, item groups, customer groups and territories. On a fresh site, the setup wizard is completed with
that company. A site that is set up already gets only the company, which makes its own warehouses and accounts.
"""

import frappe
from frappe.utils import getdate

from easypost_shipping.install import set_default_units
from easypost_shipping.tests.delivery_notes import COMPANY

COMPANY_ABBR = "TEC"


def before_tests():
	if frappe.db.exists("Company", COMPANY):
		return
	if frappe.is_setup_complete():
		make_company()
	else:
		complete_setup_wizard()
		# The app was installed before the setup wizard made the units, so it could not fill its default units.
		set_default_units()
	frappe.db.commit()  # nosemgrep - the tests roll back to savepoints, and need this data kept


def complete_setup_wizard():
	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	year = getdate().year
	setup_complete(
		{
			"language": "English",
			"country": "United States",
			"timezone": "America/New_York",
			"currency": "USD",
			"company_name": COMPANY,
			"company_abbr": COMPANY_ABBR,
			"chart_of_accounts": "Standard",
			"fy_start_date": f"{year}-01-01",
			"fy_end_date": f"{year}-12-31",
		}
	)


def make_company():
	"""On insert, the company makes its chart of accounts and its default warehouses."""
	frappe.get_doc(
		doctype="Company",
		company_name=COMPANY,
		abbr=COMPANY_ABBR,
		default_currency="USD",
		country="United States",
		create_chart_of_accounts_based_on="Standard Template",
		chart_of_accounts="Standard",
	).insert(ignore_permissions=True)
