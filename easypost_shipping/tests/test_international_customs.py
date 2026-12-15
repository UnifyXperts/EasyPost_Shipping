# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
from types import SimpleNamespace

import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping import customs
from easypost_shipping.easypost_shipping.customs_items import CustomsItems
from easypost_shipping.tests.delivery_notes import ITEM, make_delivery_note, make_item
from easypost_shipping.tests.test_customs import make_draft

AUSTIN = {"name": "Jane Doe", "state": "TX", "city": "Austin", "country": "US"}
TORONTO = {"name": "Sam Lee", "state": "ON", "city": "Toronto", "country": "CA"}
FPO = {"name": "Quinton", "state": "AP", "city": "FPO", "country": "US"}
TARIFF = "3916.90.5000"


def turn_international_on(on: int = 1):
	frappe.db.set_single_value("EasyPost Settings", "international_shipping_enabled", on)
	frappe.clear_document_cache("EasyPost Settings")


def set_item_customs(tariff: str | None = TARIFF, origin: str | None = "Canada"):
	if tariff and not frappe.db.exists("Customs Tariff Number", tariff):
		frappe.get_doc(doctype="Customs Tariff Number", tariff_number=tariff, description="Plastic").insert()
	frappe.db.set_value("Item", ITEM, {"customs_tariff_number": tariff, "country_of_origin": origin})
	frappe.clear_document_cache("Item", ITEM)


class TestInternationalCustoms(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_international_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_international_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		turn_international_on()
		make_item(weight_per_unit=2, weight_uom="Pound")
		set_item_customs()

	def test_the_setting_is_off_by_default(self):
		field = frappe.get_meta("EasyPost Settings").get_field("international_shipping_enabled")

		self.assertEqual(field.fieldtype, "Check")
		self.assertEqual(str(field.default), "0")

	def test_the_route_is_international_military_or_domestic(self):
		self.assertEqual(customs.get_route(AUSTIN, TORONTO), customs.INTERNATIONAL)
		self.assertEqual(customs.get_route(AUSTIN, FPO), customs.MILITARY)
		self.assertIsNone(customs.get_route(AUSTIN, {**AUSTIN, "city": "Dallas"}))

	def test_another_country_is_refused_while_the_setting_is_off(self):
		draft = make_draft(make_delivery_note(qty=1).name)
		turn_international_on(0)

		with self.assertRaises(frappe.ValidationError):
			customs.get_customs(draft, AUSTIN, TORONTO)
		self.assertIn("Ship to Other Countries", frappe.message_log[-1]["message"])
		self.assertIn("Add Label Made Elsewhere", frappe.message_log[-1]["message"])
		frappe.clear_messages()

	def test_the_form_is_told_which_routes_are_on(self):
		self.assertEqual(customs.customs_settings(), {"military": False, "international": True})

	def test_the_items_carry_the_tariff_number_and_the_country_of_origin_of_the_item(self):
		form = customs.get_customs(make_draft(make_delivery_note(qty=3).name), AUSTIN, TORONTO)

		self.assertEqual(form["customs_signer"], "Jane Doe")
		self.assertEqual(form["eel_pfc"], customs.DEFAULT_EXPORT_FILING)
		self.assertEqual(
			form["customs_items"],
			[
				{
					"description": "PLA 3D printer filament, 1.75 mm",
					"quantity": 3,
					"weight": 96.0,
					"value": 30.0,
					"origin_country": "CA",
					"hs_tariff_number": TARIFF,
				}
			],
		)

	def test_an_item_without_customs_details_comes_from_the_country_of_the_sender(self):
		set_item_customs(tariff=None, origin=None)

		items = customs.get_customs(make_draft(make_delivery_note(qty=1).name), AUSTIN, TORONTO)[
			"customs_items"
		]

		self.assertEqual(items[0]["origin_country"], "US")
		self.assertNotIn("hs_tariff_number", items[0])

	def test_goods_that_leave_another_country_get_no_us_legend(self):
		note = make_delivery_note(qty=1).name

		# The field defaults to the US legend, which does not apply here.
		form = customs.get_customs(make_draft(note, export_filing="NOEEI 30.37(a)"), TORONTO, AUSTIN)
		self.assertNotIn("eel_pfc", form)

		form = customs.get_customs(make_draft(note, export_filing="EXEMPT 1"), TORONTO, AUSTIN)
		self.assertEqual(form["eel_pfc"], "EXEMPT 1")

	def test_a_value_in_another_currency_names_its_currency(self):
		row = frappe._dict(
			item_code=ITEM, item_name=ITEM, qty=1, total_weight=1, weight_uom="Pound", base_amount=25
		)

		self.assertEqual(CustomsItems([row], "CA", "CAD").build()[0]["currency"], "CAD")
		self.assertNotIn("currency", CustomsItems([row], "US", "USD").build()[0])

	def test_an_order_is_described_by_its_item_names(self):
		# A dict has its own items method, so the order is a namespace.
		order = SimpleNamespace(
			company=frappe.db.get_value("Delivery Note", make_delivery_note(qty=1).name, "company"),
			items=[
				frappe._dict(
					item_code=ITEM,
					item_name="  PLA filament  ",
					qty=2,
					total_weight=4,
					weight_uom="Pound",
					base_amount=20,
				)
			],
		)

		form = customs.get_order_customs(order, AUSTIN, TORONTO)

		self.assertEqual(form["contents_type"], "merchandise")
		self.assertEqual(form["customs_items"][0]["description"], "PLA filament")
		self.assertEqual(form["customs_items"][0]["hs_tariff_number"], TARIFF)
		# A domestic or a military order is rated without a form.
		self.assertIsNone(customs.get_order_customs(order, AUSTIN, {**AUSTIN, "city": "Dallas"}))
		self.assertIsNone(customs.get_order_customs(order, AUSTIN, FPO))


class TestInternationalCustomsOnSave(IntegrationTestCase):
	"""The validate hook tells the user on save."""

	def setUp(self):
		frappe.db.savepoint("easypost_international_hook_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_international_hook_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		turn_international_on()
		make_item(weight_per_unit=2, weight_uom="Pound")

	def make_address(self, city: str, state: str, country: str) -> str:
		return (
			frappe.get_doc(
				doctype="Address",
				address_title="_Test EP International",
				address_line1="100 King Street West",
				city=city,
				state=state,
				pincode="M5X 1A9",
				country=country,
			)
			.insert()
			.name
		)

	def make_shipment(self, description: str | None = None):
		draft = make_draft(make_delivery_note(qty=1).name, description=description)
		draft.pickup_address_name = self.make_address("Austin", "TX", "United States")
		draft.delivery_address_name = self.make_address("Toronto", "ON", "Canada")
		return draft

	def test_another_country_needs_the_description_on_save(self):
		draft = self.make_shipment()

		with self.assertRaises(frappe.ValidationError):
			customs.check_customs_details(draft)
		self.assertIn("Description of Content", frappe.message_log[-1]["message"])
		frappe.clear_messages()

		draft.description_of_content = "PLA filament"
		customs.check_customs_details(draft)

	def test_the_shipping_label_decides_the_country(self):
		draft = self.make_shipment()
		draft.ship_to_country = "United States"

		customs.check_customs_details(draft)

	def test_nothing_is_required_while_the_setting_is_off_or_without_a_pickup_address(self):
		draft = self.make_shipment()
		turn_international_on(0)
		customs.check_customs_details(draft)

		turn_international_on()
		draft.pickup_address_name = None
		customs.check_customs_details(draft)
