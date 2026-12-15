# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import add_days, today

from easypost_shipping.easypost_shipping import payloads, ship_to
from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.easypost_shipping.shipping import get_label_references, get_to_address
from easypost_shipping.patches import rename_ship_to_label_fields
from easypost_shipping.tests.delivery_notes import COMPANY, ITEM, WAREHOUSE, make_customer, make_item
from easypost_shipping.tests.test_shipping import make_contact
from easypost_shipping.tests.utils import enable_easypost, mock_response, patch_easypost

DOCTYPES = ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "Shipment")
LABEL_FIELDS = (*ship_to.FILLED_FIELDS, *ship_to.REFERENCE_FIELDS)
FROM = {
	"name": "Jane Doe",
	"company": "Northwind Outfitters",
	"country": "US",
	"state": "AR",
	"city": "Springdale",
}
BASE = {
	"name": "MSC Buyer",
	"company": "MSC",
	"street1": "1 Main Street",
	"street2": "Floor 2",
	"city": "New York",
	"state": "NY",
	"zip": "10001",
	"country": "US",
	"email": "buyer@msc.test",
}
PARCEL = {"weight": 100, "length": 10, "width": 10, "height": 10}


class TestApplyShipTo(UnitTestCase):
	def test_no_label_keeps_the_address(self):
		self.assertIs(payloads.apply_ship_to(BASE, {}), BASE)

	def test_the_label_replaces_the_address(self):
		label = {
			"name": "Kelly Drums",
			"attention": "Michael Kelly",
			"street1": "12 Drum Road",
			"street2": "",
			"city": "Austin",
			"state": "TX",
			"zip": "78701",
			"country": "US",
			"email": "michael@kellydrums.test",
		}

		result = payloads.apply_ship_to(BASE, label)

		self.assertEqual((result["company"], result["name"]), ("Kelly Drums", "Michael Kelly"))
		self.assertEqual(
			(result["street1"], result["street2"], result["city"], result["state"], result["zip"]),
			("12 Drum Road", "", "Austin", "TX", "78701"),
		)
		self.assertEqual(result["email"], "michael@kellydrums.test")
		self.assertEqual(BASE["company"], "MSC")  # the input is not changed

	def test_a_name_without_an_attention_prints_one_line(self):
		result = payloads.apply_ship_to(BASE, {"name": "Kelly Drums", "attention": ""})

		self.assertEqual((result["company"], result["name"]), ("Kelly Drums", ""))

	def test_the_parts_easypost_needs_keep_the_address_when_empty(self):
		result = payloads.apply_ship_to(
			BASE, {"street1": "", "city": "", "state": "", "zip": "", "country": ""}
		)

		self.assertEqual(
			(result["street1"], result["city"], result["state"], result["zip"], result["country"]),
			("1 Main Street", "New York", "NY", "10001", "US"),
		)
		self.assertEqual(result["street2"], "")  # an empty line 2 stays empty
		self.assertEqual((result["company"], result["name"]), ("MSC", "MSC Buyer"))  # no name at all

	def test_each_reference_goes_in_its_own_box(self):
		self.assertEqual(
			payloads.get_label_references("1234", "MSC 54321", "Receiving", "SINV-0042"),
			{
				"print_custom_1": "MSC 54321",
				"print_custom_2": "1234",
				"print_custom_2_code": "PO",
				"print_custom_3": "Receiving",
				"print_custom_3_code": "DP",
				"invoice_number": "SINV-0042",
			},
		)
		self.assertEqual(payloads.get_label_references("", " ", None, None), {})


class TestShippingLabelFields(IntegrationTestCase):
	def test_the_fields_have_the_same_names_on_every_document(self):
		for doctype in DOCTYPES:
			meta = frappe.get_meta(doctype)
			for fieldname in (*LABEL_FIELDS, "ship_to_filled"):
				self.assertTrue(meta.has_field(fieldname), f"{doctype}: {fieldname}")
				self.assertEqual(meta.get_field(fieldname).no_copy, 0, f"{doctype}: {fieldname}")

	def test_the_fields_can_change_after_submit_and_on_a_shipment_until_the_label_is_bought(self):
		editable = [field for field in LABEL_FIELDS if field not in ship_to.LOCKED_FIELDS]
		for doctype in ("Sales Order", "Delivery Note", "Sales Invoice", "Shipment"):
			for fieldname in editable:
				field = frappe.get_meta(doctype).get_field(fieldname)
				self.assertEqual(field.allow_on_submit, 1, f"{doctype}: {fieldname}")
		for fieldname in editable:
			field = frappe.get_meta("Shipment").get_field(fieldname)
			self.assertEqual(field.read_only_depends_on, "eval:doc.shipment_id", fieldname)

	def test_the_city_the_state_the_zip_and_the_country_are_read_only_on_every_document(self):
		for doctype in DOCTYPES:
			meta = frappe.get_meta(doctype)
			for fieldname in ship_to.LOCKED_FIELDS:
				self.assertEqual(meta.get_field(fieldname).read_only, 1, f"{doctype}: {fieldname}")
			for fieldname in (
				"ship_to_address_line1",
				"ship_to_address_line2",
				"ship_to_name",
				"ship_to_attention",
				"ship_to_phone",
				"ship_to_email",
				*ship_to.REFERENCE_FIELDS,
			):
				self.assertEqual(meta.get_field(fieldname).read_only, 0, f"{doctype}: {fieldname}")

	def test_there_is_no_address_dialog_any_more(self):
		self.assertFalse(hasattr(ship_to, "save_address"))
		self.assertFalse(hasattr(ship_to, "update_submitted"))

	def test_the_section_is_after_the_delivery_contact_on_the_shipment(self):
		names = [f.fieldname for f in frappe.get_meta("Shipment").fields]
		start = names.index("delivery_contact")

		self.assertEqual(names[start + 1 : start + 3], ["ship_to_label_section", "ship_to_name"])


class TestFillShipTo(IntegrationTestCase):
	def setUp(self):
		frappe.clear_messages()
		frappe.db.savepoint("easypost_fill_ship_to_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_fill_ship_to_test")
		self.customer = make_customer()
		self.contact = make_contact("Michael", "Kelly", "+1 512 555 0100").name
		frappe.clear_messages()  # making the test customer leaves a TaxJar message

	def make_address(self, line1="12 Drum Road", city="Austin", state="TX", pincode="78701", **values) -> str:
		return (
			frappe.get_doc(
				doctype="Address",
				address_title="_Test EP Label",
				address_type="Shipping",
				address_line1=line1,
				city=city,
				state=state,
				pincode=pincode,
				country="United States",
				links=[{"link_doctype": "Customer", "link_name": self.customer}],
				**values,
			)
			.insert()
			.name
		)

	def make_order(self, address: str, **values):
		order = frappe.new_doc("Sales Order")
		order.update(
			{
				"customer": self.customer,
				"customer_name": "Kelly Drums",
				"shipping_address_name": address,
				"contact_person": self.contact,
				**values,
			}
		)
		return order

	def test_a_new_order_gets_the_label_from_the_address_and_the_contact(self):
		order = self.make_order(self.make_address())

		ship_to.fill_ship_to(order)

		self.assertEqual(
			[order.get(field) for field in ship_to.FILLED_FIELDS],
			[
				"Kelly Drums",
				"Michael Kelly",
				"12 Drum Road",
				"",
				"Austin",
				"TX",
				"78701",
				"United States",
				"+1 512 555 0100",
				"michael@example.com",
			],
		)
		self.assertEqual(json.loads(order.ship_to_filled)["ship_to_city"], "Austin")
		self.assertFalse(order.label_po)  # the references are for the user

	def saved(self, order):
		"""The order as if it was saved: what has_value_changed compares with is its values now."""
		setattr(order, "__islocal", None)
		order._doc_before_save = frappe._dict(
			shipping_address_name=order.shipping_address_name, contact_person=order.contact_person
		)
		return order

	def test_a_typed_value_stays_while_the_address_and_the_contact_stay(self):
		order = self.make_order(self.make_address())
		ship_to.fill_ship_to(order)
		self.saved(order)
		order.ship_to_address_line1 = "Dock 4, 12 Drum Road"
		order.ship_to_attention = ""  # cleared on purpose

		ship_to.fill_ship_to(order)

		self.assertEqual((order.ship_to_address_line1, order.ship_to_attention), ("Dock 4, 12 Drum Road", ""))

	def test_the_locked_fields_are_the_shipping_address_on_every_save(self):
		order = self.make_order(self.make_address())
		ship_to.fill_ship_to(order)
		self.saved(order)
		# Not possible in the form. A script or an old order could still hold another place.
		order.ship_to_city, order.ship_to_state, order.ship_to_pincode, order.ship_to_country = (
			"Dallas",
			"OK",
			"73101",
			"Canada",
		)

		ship_to.fill_ship_to(order)

		self.assertEqual(
			(order.ship_to_city, order.ship_to_state, order.ship_to_pincode, order.ship_to_country),
			("Austin", "TX", "78701", "United States"),
		)

	def test_the_form_gets_the_label_of_the_address_and_the_contact_that_were_selected(self):
		address = self.make_address(line1="99 New Road", city="Dallas", state="TX", pincode="75201")

		label = ship_to.get_form_label(
			"Sales Order",
			{
				"shipping_address_name": address,
				"contact_person": self.contact,
				"customer_name": "Kelly Drums",
			},
		)

		self.assertEqual(
			(label["ship_to_address_line1"], label["ship_to_city"], label["ship_to_pincode"]),
			("99 New Road", "Dallas", "75201"),
		)
		self.assertEqual(
			(label["ship_to_name"], label["ship_to_attention"]), ("Kelly Drums", "Michael Kelly")
		)
		self.assertEqual(label["ship_to_phone"], "+1 512 555 0100")

	def test_the_form_gets_the_label_of_a_shipment_from_its_delivery_address(self):
		address = self.make_address(city="Boston", state="MA", pincode="02101")

		label = ship_to.get_form_label(
			"Shipment", {"delivery_address_name": address, "delivery_contact_name": self.contact}
		)

		self.assertEqual((label["ship_to_city"], label["ship_to_state"]), ("Boston", "MA"))

	def test_the_form_call_refuses_another_doctype_and_gives_nothing_for_an_address_that_cannot_be_read(self):
		with self.assertRaises(frappe.ValidationError):
			ship_to.get_form_label("Purchase Order", {})
		frappe.clear_messages()

		address = self.make_address()
		if not frappe.db.exists("User", "easypost-label-no-access@example.com"):
			frappe.get_doc(
				doctype="User", email="easypost-label-no-access@example.com", first_name="No Access"
			).insert()
		frappe.set_user("easypost-label-no-access@example.com")
		self.addCleanup(frappe.set_user, "Administrator")

		self.assertEqual(ship_to.get_form_label("Sales Order", {"shipping_address_name": address}), {})

	def test_the_street_lines_stay_when_the_locked_fields_are_filled_again(self):
		order = self.make_order(self.make_address())
		ship_to.fill_ship_to(order)
		self.saved(order)
		order.ship_to_address_line1 = "Dock 4, 12 Drum Road"
		order.ship_to_address_line2 = "Gate B"

		ship_to.fill_ship_to(order)

		self.assertEqual(
			(order.ship_to_address_line1, order.ship_to_address_line2), ("Dock 4, 12 Drum Road", "Gate B")
		)
		self.assertEqual(order.ship_to_city, "Austin")

	def test_a_new_shipping_address_resets_the_whole_label(self):
		order = self.make_order(self.make_address())
		ship_to.fill_ship_to(order)
		self.saved(order)
		order.ship_to_address_line1 = "Dock 4, 12 Drum Road"
		order.ship_to_phone = "+1 646 555 0100"

		order.shipping_address_name = self.make_address(line1="99 New Road", city="Dallas", pincode="75201")
		ship_to.fill_ship_to(order)

		self.assertEqual(
			(order.ship_to_address_line1, order.ship_to_city, order.ship_to_pincode),
			("99 New Road", "Dallas", "75201"),
		)
		self.assertEqual(order.ship_to_phone, "+1 512 555 0100")  # from the contact again

	def test_a_new_contact_resets_the_phone_and_the_email_only(self):
		order = self.make_order(self.make_address())
		ship_to.fill_ship_to(order)
		self.saved(order)
		order.ship_to_address_line1 = "Dock 4, 12 Drum Road"
		order.ship_to_phone = "+1 646 555 0100"

		order.contact_person = make_contact("Sara", "Lee", "+1 214 555 0100").name
		ship_to.fill_ship_to(order)

		self.assertEqual((order.ship_to_phone, order.ship_to_email), ("+1 214 555 0100", "sara@example.com"))
		self.assertEqual(order.ship_to_address_line1, "Dock 4, 12 Drum Road")

	def test_a_value_from_before_the_section_is_kept(self):
		order = self.make_order(
			self.make_address(), ship_to_name="Kept Name", ship_to_phone="+1 646 555 0100"
		)

		ship_to.fill_ship_to(order)

		self.assertEqual((order.ship_to_name, order.ship_to_phone), ("Kept Name", "+1 646 555 0100"))
		self.assertEqual(order.ship_to_city, "Austin")

	def test_the_shopify_shipping_phone_comes_first(self):
		order = self.make_order(self.make_address())
		order.custom_shipping_phone = "+1 737 555 0100"

		ship_to.fill_ship_to(order)

		self.assertEqual(order.ship_to_phone, "+1 737 555 0100")

	def test_the_company_of_the_address_is_the_name_and_its_person_the_attention(self):
		address = self.make_address(first_name="Maria", last_name="Lopez", company_name="Lopez Tools")
		order = self.make_order(address)

		ship_to.fill_ship_to(order)

		self.assertEqual((order.ship_to_name, order.ship_to_attention), ("Lopez Tools", "Maria Lopez"))

	def test_the_person_of_an_address_without_a_company_is_the_name_and_the_attention(self):
		order = self.make_order(self.make_address(first_name="Maria", last_name="Lopez"))

		ship_to.fill_ship_to(order)

		self.assertEqual((order.ship_to_name, order.ship_to_attention), ("Maria Lopez", "Maria Lopez"))

	def test_an_address_without_a_person_or_a_company_uses_the_customer_and_the_contact(self):
		order = self.make_order(self.make_address(first_name=" ", company_name=""))

		ship_to.fill_ship_to(order)

		self.assertEqual((order.ship_to_name, order.ship_to_attention), ("Kelly Drums", "Michael Kelly"))

	def test_a_submitted_document_and_one_without_an_address_are_not_filled(self):
		submitted = self.make_order(self.make_address())
		submitted.docstatus = 1
		ship_to.fill_ship_to(submitted)
		self.assertFalse(submitted.ship_to_city)

		no_address = self.make_order(None)
		ship_to.fill_ship_to(no_address)
		self.assertFalse(no_address.ship_to_city)

	def test_another_state_or_zip_than_the_address_warns_about_the_tax(self):
		order = self.make_order(self.make_address())
		ship_to.fill_ship_to(order)
		self.assertEqual(frappe.message_log, [])

		order.ship_to_state, order.ship_to_pincode = "OK", "73101"
		ship_to.warn_about_tax(order)

		self.assertIn("The tax is worked out for the Shipping Address", str(frappe.message_log[-1]))
		frappe.clear_messages()

	def test_the_label_of_a_shipment_uses_the_fields(self):
		address = self.make_address()
		shipment = frappe.new_doc("Shipment")
		shipment.update(
			{
				"delivery_to_type": "Customer",
				"delivery_customer": self.customer,
				"delivery_address_name": address,
				"delivery_contact_name": self.contact,
			}
		)
		plain = get_to_address(shipment)
		ship_to.fill_ship_to(shipment)
		shipment.ship_to_address_line2 = "Suite 4"
		shipment.ship_to_attention = "Receiving"

		label = get_to_address(shipment)

		self.assertEqual((plain["street2"], label["street2"]), ("", "Suite 4"))
		self.assertEqual(
			(label["name"], label["street1"], label["city"]), ("Receiving", "12 Drum Road", "Austin")
		)
		self.assertEqual(label["country"], "US")
		self.assertEqual(get_label_references(shipment), {})

	def test_the_references_go_on_the_shipment_and_on_each_shipment_of_an_order(self):
		frappe.clear_document_cache("EasyPost Settings")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings")
		enable_easypost()
		client = get_easypost_client()
		references = payloads.get_label_references("1234", "MSC 54321")

		with patch_easypost(mock_response(200, {"id": "order_1", "rates": []})) as request:
			client.rate("S", FROM, FROM, [PARCEL, PARCEL], [], references=references)
		order = request.call_args.kwargs["json"]["order"]
		self.assertEqual([s["options"]["print_custom_2"] for s in order["shipments"]], ["1234", "1234"])


class TestRenameShipToLabelFields(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_ship_to_patch_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_ship_to_patch_test")

	def test_the_patch_runs_twice_and_keeps_a_ship_to_name(self):
		shipment = frappe.new_doc("Shipment")
		shipment.update({"delivery_to_type": "Customer", "ship_to_name": "Kept"})
		shipment.set_new_name()
		shipment.db_insert()

		with patch.object(rename_ship_to_label_fields, "sync_customizations"):
			rename_ship_to_label_fields.execute()
			rename_ship_to_label_fields.execute()

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "ship_to_name"), "Kept")

	def test_the_name_comes_from_the_attention_else_the_company(self):
		# The old columns stay in the table after their Custom Field is deleted, as they do on a site.
		if not frappe.db.has_column("Shipment", "label_attention"):
			self.skipTest("This site never had the old columns")

		names = []
		for attention, company in (("Michael Kelly", "Kelly Drums"), ("", "Kelly Drums")):
			shipment = frappe.new_doc("Shipment")
			shipment.update({"delivery_to_type": "Customer"})
			shipment.set_new_name()
			shipment.db_insert()
			frappe.db.sql(
				"UPDATE `tabShipment` SET label_attention=%s, label_company=%s WHERE name=%s",
				(attention, company, shipment.name),
			)
			names.append(shipment.name)

		with patch.object(rename_ship_to_label_fields, "sync_customizations"):
			rename_ship_to_label_fields.execute()

		self.assertEqual(
			[frappe.db.get_value("Shipment", name, "ship_to_name") for name in names],
			["Michael Kelly", "Kelly Drums"],
		)


class TestShippingLabelCarriesThrough(IntegrationTestCase):
	"""ERPNext copies fields of the same name from one document to the next."""

	def setUp(self):
		frappe.db.savepoint("easypost_ship_to_chain_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_ship_to_chain_test")

	def test_the_label_goes_from_the_sales_order_to_the_delivery_note_and_the_invoice(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice

		make_item(weight_per_unit=2, weight_uom="Pound")
		values = {
			"ship_to_name": "Kelly Drums",
			"ship_to_attention": "Michael Kelly",
			"label_po": "1234",
			"label_reference": "MSC 54321",
			"label_invoice": "SINV-0042",
			"label_department": "Receiving",
		}
		order = frappe.get_doc(
			doctype="Sales Order",
			company=COMPANY,
			customer=make_customer(),
			transaction_date=today(),
			delivery_date=add_days(today(), 3),
			items=[{"item_code": ITEM, "qty": 1, "rate": 10, "warehouse": WAREHOUSE}],
			**values,
		).insert()
		try:
			order.submit()
		except frappe.ValidationError as e:
			self.skipTest(f"The Sales Order cannot be submitted on this site: {e}")

		for made in (make_delivery_note(order.name), make_sales_invoice(order.name)):
			self.assertEqual({field: made.get(field) for field in values}, values, made.doctype)
