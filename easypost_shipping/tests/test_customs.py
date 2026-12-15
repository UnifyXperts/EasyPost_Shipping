# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping import customs, payloads
from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.tests.delivery_notes import ITEM, make_delivery_note, make_item
from easypost_shipping.tests.utils import enable_easypost, mock_response, patch_easypost

FPO = {"name": "Quinton", "state": "AP", "city": "FPO", "country": "US"}
AUSTIN = {"name": "Jane Doe", "state": "TX", "city": "Austin", "country": "US"}
PARCEL = {"weight": 128, "length": 11, "width": 11, "height": 5}
CUSTOMS = payloads.get_customs_info(
	[{"description": "PLA", "quantity": 1, "weight": 7, "value": 9}], "Jane Doe"
)


def turn_military_on(on: int = 1):
	frappe.db.set_single_value("EasyPost Settings", "military_shipping_enabled", on)
	frappe.clear_document_cache("EasyPost Settings")


def make_draft(
	*notes: str,
	description: str | None = "PLA 3D printer filament, 1.75 mm",
	contents_type: str = "Merchandise",
	explanation: str | None = None,
	export_filing: str | None = None,
):
	shipment = frappe.new_doc("Shipment")
	shipment.description_of_content = description
	shipment.customs_contents_type = contents_type
	shipment.customs_contents_explanation = explanation
	shipment.customs_export_filing = export_filing
	for note in notes:
		shipment.append("shipment_delivery_note", {"delivery_note": note})
	return shipment


class TestCustoms(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_customs_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_customs_test")
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		turn_military_on()

	def test_the_setting_is_off_by_default(self):
		field = frappe.get_meta("EasyPost Settings").get_field("military_shipping_enabled")

		self.assertEqual(field.fieldtype, "Check")
		self.assertEqual(str(field.default), "0")

	def test_a_military_address_is_refused_while_the_setting_is_off(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		draft = make_draft(make_delivery_note(qty=1).name)
		turn_military_on(0)

		with self.assertRaises(frappe.ValidationError):
			customs.get_customs(draft, AUSTIN, FPO)
		self.assertIn("turned off", frappe.message_log[-1]["message"])
		self.assertIn("Add Label Made Elsewhere", frappe.message_log[-1]["message"])
		frappe.clear_messages()

		# Another address is not affected.
		self.assertIsNone(
			customs.get_customs(draft, AUSTIN, {"state": "NY", "city": "New York", "country": "US"})
		)

	def test_the_form_is_told_whether_the_setting_is_on(self):
		self.assertTrue(customs.military_enabled())
		turn_military_on(0)
		self.assertFalse(customs.military_enabled())

	def test_customs_items_have_quantity_ounces_and_amount_of_each_item(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		note = make_delivery_note(qty=3)

		items = customs.get_customs_items(make_draft(note.name))

		self.assertEqual(
			items,
			[
				{
					"description": "PLA 3D printer filament, 1.75 mm",
					"quantity": 3,
					"weight": 96.0,
					"value": 30.0,
					"origin_country": "US",
				}
			],
		)

	def test_every_item_gets_the_description_of_content(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		note = make_delivery_note(qty=1)
		note.append("items", {"item_code": ITEM, "qty": 2, "rate": 10, "warehouse": note.items[0].warehouse})
		note.save()

		items = customs.get_customs_items(make_draft(note.name, description="  Filament  "))

		self.assertEqual([i["description"] for i in items], ["Filament", "Filament"])

	def test_the_contents_type_goes_to_easypost_in_its_own_words(self):
		for label, value in (
			("Merchandise", "merchandise"),
			("Returned Goods", "returned_goods"),
			("Documents", "documents"),
			("Gift", "gift"),
			("Sample", "sample"),
		):
			self.assertEqual(customs.get_contents(make_draft(contents_type=label)), (value, None), label)

	def test_a_shipment_made_before_the_field_is_merchandise(self):
		draft = make_draft()
		draft.customs_contents_type = None

		self.assertEqual(customs.get_contents(draft), ("merchandise", None))

	def test_other_needs_an_explanation_and_sends_it(self):
		with self.assertRaises(frappe.ValidationError):
			customs.get_contents(make_draft(contents_type="Other"))
		self.assertIn("Contents Explanation", frappe.message_log[-1]["message"])
		frappe.clear_messages()

		self.assertEqual(
			customs.get_contents(make_draft(contents_type="Other", explanation=" Replacement spool ")),
			("other", "Replacement spool"),
		)
		info = payloads.get_customs_info([], "Jane", "other", "Replacement spool")
		self.assertEqual(
			(info["contents_type"], info["contents_explanation"]), ("other", "Replacement spool")
		)
		self.assertNotIn("contents_explanation", payloads.get_customs_info([], "Jane"))

	def test_the_contents_type_is_in_the_customs_form_and_the_fingerprint(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		note = make_delivery_note(qty=1).name

		sample = customs.get_customs(make_draft(note, contents_type="Sample"), AUSTIN, FPO)
		sold = customs.get_customs(make_draft(note), AUSTIN, FPO)

		self.assertEqual((sample["contents_type"], sold["contents_type"]), ("sample", "merchandise"))
		self.assertNotEqual(
			payloads.get_rate_fingerprint(AUSTIN, FPO, [PARCEL], None, sample),
			payloads.get_rate_fingerprint(AUSTIN, FPO, [PARCEL], None, sold),
		)

	def test_the_export_filing_is_the_legend_unless_the_user_chose_another(self):
		self.assertEqual(customs.get_export_filing(make_draft()), "NOEEI 30.37(a)")
		self.assertEqual(
			customs.get_export_filing(make_draft(export_filing="  X20261103123456 ")), "X20261103123456"
		)

	def test_the_export_filing_goes_to_easypost_as_eel_pfc(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		note = make_delivery_note(qty=1).name

		form = customs.get_customs(make_draft(note, export_filing="X20261103123456"), AUSTIN, FPO)
		default = customs.get_customs(make_draft(note), AUSTIN, FPO)

		self.assertEqual(form["eel_pfc"], "X20261103123456")
		self.assertEqual(default["eel_pfc"], "NOEEI 30.37(a)")
		self.assertNotIn("eel_pfc", payloads.get_customs_info([], "Jane"))

	def test_a_value_above_the_limit_warns_and_does_not_stop(self):
		low = [{"value": 1200}, {"value": 1300}]
		high = [{"value": 2500}, {"value": 2000}]

		customs.warn_about_export_filing(low, "NOEEI 30.37(a)")
		self.assertEqual(frappe.message_log, [])

		customs.warn_about_export_filing(high, "X20261103123456")
		self.assertEqual(frappe.message_log, [])

		customs.warn_about_export_filing(high, "NOEEI 30.37(a)")
		message = frappe.message_log[-1]["message"]
		self.assertIn("4,500", message)
		self.assertIn("AES ITN", message)
		frappe.clear_messages()

	def test_the_fields_are_on_the_shipment_after_the_description(self):
		names = [f.fieldname for f in frappe.get_meta("Shipment").fields]
		start = names.index("description_of_content")

		self.assertEqual(
			names[start + 1 : start + 4],
			["customs_contents_type", "customs_contents_explanation", "customs_export_filing"],
		)
		self.assertEqual(
			frappe.get_meta("Shipment").get_field("customs_contents_type").default, "Merchandise"
		)

	def test_the_description_of_content_is_required(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		note = make_delivery_note(qty=1)

		for description in (None, "", "   "):
			with self.assertRaises(frappe.ValidationError):
				customs.get_customs_items(make_draft(note.name, description=description))
			self.assertIn("Description of Content", frappe.message_log[-1]["message"])
			frappe.clear_messages()

	def test_an_item_without_weight_stops_with_a_message_that_says_what_to_set(self):
		make_item(weight_per_unit=0, weight_uom=None)
		note = make_delivery_note(qty=3)

		with self.assertRaises(frappe.ValidationError):
			customs.get_customs_items(make_draft(note.name))
		self.assertIn("Weight Per Unit", frappe.message_log[-1]["message"])
		frappe.clear_messages()

	def test_only_a_military_address_gets_customs(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		draft = make_draft(make_delivery_note(qty=1).name)

		self.assertIsNone(
			customs.get_customs(draft, AUSTIN, {"state": "NY", "city": "New York", "country": "US"})
		)
		form = customs.get_customs(draft, AUSTIN, FPO)

		self.assertEqual(form["customs_signer"], "Jane Doe")
		self.assertEqual(len(form["customs_items"]), 1)

	def test_customs_go_on_the_shipment_and_on_the_order(self):
		enable_easypost()
		client = get_easypost_client()

		with patch_easypost(mock_response(200, {"id": "shp_1", "rates": []})) as request:
			client.rate("S", AUSTIN, FPO, [PARCEL], [], customs=CUSTOMS)
		self.assertEqual(request.call_args.kwargs["json"]["shipment"]["customs_info"], CUSTOMS)

		with patch_easypost(mock_response(200, {"id": "order_1", "rates": []})) as request:
			client.rate("S", AUSTIN, FPO, [PARCEL, PARCEL], [], customs=CUSTOMS)
		self.assertEqual(request.call_args.kwargs["json"]["order"]["customs_info"], CUSTOMS)

		with patch_easypost(mock_response(200, {"id": "shp_1", "rates": []})) as request:
			client.rate("S", AUSTIN, AUSTIN, [PARCEL], [])
		self.assertNotIn("customs_info", request.call_args.kwargs["json"]["shipment"])

	def test_a_change_of_the_customs_items_changes_the_fingerprint(self):
		other = payloads.get_customs_info(
			[{"description": "PLA", "quantity": 2, "weight": 14, "value": 18}], "Jane Doe"
		)
		without = payloads.get_rate_fingerprint(AUSTIN, FPO, [PARCEL], None)

		self.assertEqual(payloads.get_rate_fingerprint(AUSTIN, FPO, [PARCEL], None, None), without)
		self.assertNotEqual(payloads.get_rate_fingerprint(AUSTIN, FPO, [PARCEL], None, CUSTOMS), without)
		self.assertNotEqual(
			payloads.get_rate_fingerprint(AUSTIN, FPO, [PARCEL], None, CUSTOMS),
			payloads.get_rate_fingerprint(AUSTIN, FPO, [PARCEL], None, other),
		)


class TestCheckCustomsDetails(IntegrationTestCase):
	"""The validate hook tells the user on save."""

	def setUp(self):
		frappe.db.savepoint("easypost_customs_hook_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_customs_hook_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		turn_military_on()

	def make_address(self, city: str, state: str) -> str:
		return (
			frappe.get_doc(
				doctype="Address",
				address_title="_Test EP Customs",
				address_line1="PSC 559 Box 5428",
				city=city,
				state=state,
				pincode="96377",
				country="United States",
			)
			.insert()
			.name
		)

	def test_a_military_address_needs_the_description_and_the_weights(self):
		make_item(weight_per_unit=2, weight_uom="Pound")
		draft = make_draft(make_delivery_note(qty=1).name, description=None)
		draft.delivery_address_name = self.make_address("FPO", "AP")

		with self.assertRaises(frappe.ValidationError):
			customs.check_customs_details(draft)
		frappe.clear_messages()

		draft.description_of_content = "PLA filament"
		customs.check_customs_details(draft)

		make_item(weight_per_unit=0, weight_uom=None)
		draft.set("shipment_delivery_note", [{"delivery_note": make_delivery_note(qty=1).name}])
		with self.assertRaises(frappe.ValidationError):
			customs.check_customs_details(draft)
		self.assertIn("Weight Per Unit", frappe.message_log[-1]["message"])
		frappe.clear_messages()

	def test_nothing_is_required_while_the_setting_is_off(self):
		draft = make_draft(make_delivery_note(qty=1).name, description=None)
		draft.delivery_address_name = self.make_address("FPO", "AP")
		turn_military_on(0)

		customs.check_customs_details(draft)

	def test_another_address_and_a_submitted_shipment_are_left_alone(self):
		make_item(weight_per_unit=0, weight_uom=None)
		draft = make_draft(make_delivery_note(qty=1).name, description=None)
		draft.delivery_address_name = self.make_address("Austin", "TX")

		customs.check_customs_details(draft)

		draft.delivery_address_name = self.make_address("FPO", "AP")
		draft.docstatus = 1
		customs.check_customs_details(draft)
