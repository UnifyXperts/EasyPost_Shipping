# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The customs items of a customs form (customs.py), with the Customs Tariff Number and the Country of Origin
of each Item."""

import frappe
from frappe import _
from frappe.utils import escape_html, flt

from easypost_shipping.easypost_shipping.parcels import WeightConverter

ITEM_FIELDS = ["item_code", "item_name", "qty", "total_weight", "weight_uom", "base_amount"]


class CustomsItems:
	"""The customs items of some item rows: Delivery Note Items, or the items of a Quotation or a Sales Order.

	`description` describes every item when given (the Description of Content), else each Item Name does.
	"""

	def __init__(self, rows: list, origin: str, currency: str, description: str | None = None):
		self.rows, self.origin, self.currency, self.description = rows, origin, currency, description
		self.converter = WeightConverter("Ounce")

	def build(self) -> list[dict]:
		if not self.rows:
			frappe.throw(_("The customs form needs the items."), title=_("Customs Details Needed"))

		item_details = self.get_item_details()
		return [self.make_item(row, item_details.get(row.item_code) or {}) for row in self.rows]

	def make_item(self, row, details: dict) -> dict:
		weight = self.converter.convert(row.total_weight, row.weight_uom)
		if weight <= 0:
			frappe.throw(
				_(
					"The customs form needs the weight of each item. Set Weight Per Unit on the Item {0}."
				).format(frappe.bold(escape_html(row.item_code))),
				title=_("Customs Details Needed"),
			)

		item = {
			"description": self.description or (row.item_name or row.item_code).strip(),
			"quantity": row.qty,
			"weight": round(weight, 1),
			"value": round(flt(row.base_amount), 2),
			"origin_country": details.get("origin") or self.origin,
		}
		if details.get("tariff_number"):
			item["hs_tariff_number"] = details["tariff_number"]
		# EasyPost reads the value in USD unless told otherwise.
		if self.currency and self.currency != "USD":
			item["currency"] = self.currency
		return item

	def get_item_details(self) -> dict:
		"""The Customs Tariff Number and the Country of Origin of each Item, in two queries."""
		item_codes = list({row.item_code for row in self.rows})
		items = frappe.get_all(
			"Item",
			filters={"name": ["in", item_codes]},
			fields=["name", "customs_tariff_number", "country_of_origin"],
		)
		countries = {item.country_of_origin for item in items if item.country_of_origin}
		codes = (
			dict(
				frappe.get_all(
					"Country",
					filters={"name": ["in", list(countries)]},
					fields=["name", "code"],
					as_list=True,
				)
			)
			if countries
			else {}
		)
		return {
			item.name: {
				"tariff_number": (item.customs_tariff_number or "").strip(),
				"origin": (codes.get(item.country_of_origin) or "").upper(),
			}
			for item in items
		}
