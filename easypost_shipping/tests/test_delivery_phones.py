# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping.delivery_phones import set_delivery_phone
from easypost_shipping.easypost_shipping.shipping import get_to_address
from easypost_shipping.tests.test_shipping import make_address, make_contact


def make_draft(address=None, contact=None, phone=None):
	shipment = frappe.new_doc("Shipment")
	shipment.update(
		{
			"delivery_to_type": "Customer",
			"delivery_address_name": address,
			"delivery_contact_name": contact,
			"delivery_contact_phone": phone,
		}
	)
	return shipment


class TestDeliveryPhone(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_delivery_phone_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_delivery_phone_test")
		self.address = make_address("_Test EP Phone To", "New York", "NY", "10001")
		self.contact = make_contact("Phone", "Person", "+1 212 555 0100")

	def test_the_field_is_on_the_shipment_and_can_be_edited_until_the_label_is_bought(self):
		field = frappe.get_meta("Shipment").get_field("delivery_contact_phone")

		self.assertEqual((field.fieldtype, field.options), ("Data", "Phone"))
		self.assertEqual(field.allow_on_submit, 1)
		self.assertEqual(field.read_only_depends_on, "eval:doc.shipment_id")

	def test_the_phone_comes_from_the_contact(self):
		draft = make_draft(self.address.name, self.contact.name)

		set_delivery_phone(draft)

		self.assertEqual(draft.delivery_contact_phone, "+1 212 555 0100")

	def test_without_a_contact_phone_it_comes_from_the_address(self):
		self.address.db_set("phone", "+1 212 555 0199")
		contact = frappe.get_doc(doctype="Contact", first_name="NoPhone", last_name="Person").insert()
		draft = make_draft(self.address.name, contact.name)

		set_delivery_phone(draft)

		self.assertEqual(draft.delivery_contact_phone, "+1 212 555 0199")

	def test_without_any_phone_it_stays_empty(self):
		draft = make_draft(self.address.name, None)

		set_delivery_phone(draft)

		self.assertFalse(draft.delivery_contact_phone)

	def make_saved_draft(self, phone):
		shipment = frappe.new_doc("Shipment")
		shipment.update(
			{
				"delivery_to_type": "Customer",
				"delivery_address_name": self.address.name,
				"delivery_contact_name": self.contact.name,
				"delivery_contact_phone": phone,
			}
		)
		shipment.set_new_name()
		shipment.db_insert()
		saved = frappe.get_doc("Shipment", shipment.name)
		# Frappe keeps the saved copy while it validates. It is what has_value_changed compares with.
		saved._doc_before_save = frappe.get_doc("Shipment", shipment.name)
		return saved

	def test_a_number_that_was_typed_stays_when_the_contact_or_address_changes(self):
		saved = self.make_saved_draft("+1 999 555 0100")

		set_delivery_phone(saved)
		self.assertEqual(saved.delivery_contact_phone, "+1 999 555 0100")

		saved.delivery_contact_name = make_contact("Other", "Person", "+1 212 555 0123").name
		set_delivery_phone(saved)
		self.assertEqual(saved.delivery_contact_phone, "+1 999 555 0100")

		saved.delivery_address_name = make_address("_Test EP Phone Other", "Boston", "MA", "02101").name
		set_delivery_phone(saved)
		self.assertEqual(saved.delivery_contact_phone, "+1 999 555 0100")

	def test_a_number_that_was_fetched_is_replaced_when_the_contact_changes(self):
		saved = self.make_saved_draft("+1 212 555 0100")  # the number of the Contact

		saved.delivery_contact_name = make_contact("Other", "Person", "+1 212 555 0123").name
		set_delivery_phone(saved)

		self.assertEqual(saved.delivery_contact_phone, "+1 212 555 0123")

	def test_a_number_that_was_typed_on_a_new_shipment_is_kept(self):
		draft = make_draft(self.address.name, self.contact.name, "+1 999 555 0100")

		set_delivery_phone(draft)

		self.assertEqual(draft.delivery_contact_phone, "+1 999 555 0100")

	def test_a_number_that_was_cleared_is_fetched_again(self):
		saved = self.make_saved_draft("+1 999 555 0100")
		saved.delivery_contact_phone = None

		set_delivery_phone(saved)

		self.assertEqual(saved.delivery_contact_phone, "+1 212 555 0100")

	def test_a_new_contact_without_a_phone_empties_the_field_and_does_not_keep_the_old_number(self):
		shipment = frappe.new_doc("Shipment")
		shipment.update(
			{
				"delivery_to_type": "Customer",
				"delivery_address_name": self.address.name,
				"delivery_contact_name": self.contact.name,
				"delivery_contact_phone": "+1 212 555 0100",
			}
		)
		shipment.set_new_name()
		shipment.db_insert()
		saved = frappe.get_doc("Shipment", shipment.name)
		saved._doc_before_save = frappe.get_doc("Shipment", shipment.name)

		saved.delivery_contact_name = (
			frappe.get_doc(doctype="Contact", first_name="NoPhone", last_name="Person").insert().name
		)
		set_delivery_phone(saved)

		self.assertFalse(saved.delivery_contact_phone)

	def test_a_submitted_shipment_and_another_kind_of_party_are_left_alone(self):
		submitted = make_draft(self.address.name, self.contact.name)
		submitted.docstatus = 1
		set_delivery_phone(submitted)
		self.assertFalse(submitted.delivery_contact_phone)

		supplier = make_draft(self.address.name, self.contact.name)
		supplier.delivery_to_type = "Supplier"
		set_delivery_phone(supplier)
		self.assertFalse(supplier.delivery_contact_phone)

	def test_the_label_uses_the_shipment_phone_then_the_contact_then_the_address(self):
		self.address.db_set("phone", "+1 212 555 0199")
		draft = make_draft(self.address.name, self.contact.name)

		self.assertEqual(
			get_to_address(draft)["phone"], "+1 212 555 0100"
		)  # the Contact is before the Address

		draft.delivery_contact_phone = "+1 646 555 0100"
		self.assertEqual(get_to_address(draft)["phone"], "+1 646 555 0100")

		draft.delivery_contact_phone = None
		draft.delivery_contact_name = None
		self.assertEqual(get_to_address(draft)["phone"], "+1 212 555 0199")


class TestFillDeliveryPhone(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_phone_patch_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_phone_patch_test")
		self.address = make_address("_Test EP Patch To", "New York", "NY", "10001")
		self.contact = make_contact("Patch", "Person", "+1 212 555 0100")

	def make_saved(self, contact=None, address=None, phone=None, party="Customer") -> str:
		"""A Shipment written to the database as it is, like one that was saved before the field."""
		shipment = frappe.new_doc("Shipment")
		shipment.update(
			{
				"delivery_to_type": party,
				"delivery_contact_name": contact,
				"delivery_address_name": address,
				"delivery_contact_phone": phone,
			}
		)
		shipment.set_new_name()
		shipment.db_insert()
		frappe.db.set_value(
			"Shipment", shipment.name, "modified", "2026-10-01 10:00:00", update_modified=False
		)
		return shipment.name

	def run_patch(self):
		from unittest.mock import patch

		from easypost_shipping.patches import fill_delivery_phone

		with patch.object(fill_delivery_phone, "sync_customizations"):
			fill_delivery_phone.execute()

	def phone_of(self, shipment: str):
		return frappe.db.get_value("Shipment", shipment, "delivery_contact_phone")

	def test_the_phone_comes_from_the_contact_else_from_the_address(self):
		self.address.db_set("phone", "+1 212 555 0199")
		no_phone = frappe.get_doc(doctype="Contact", first_name="NoPhone", last_name="Patch").insert()
		from_contact = self.make_saved(self.contact.name, self.address.name)
		from_address = self.make_saved(no_phone.name, self.address.name)

		self.run_patch()

		self.assertEqual(self.phone_of(from_contact), "+1 212 555 0100")
		self.assertEqual(self.phone_of(from_address), "+1 212 555 0199")

	def test_a_phone_that_is_there_and_a_shipment_without_any_number_are_not_changed(self):
		typed = self.make_saved(self.contact.name, self.address.name, phone="+1 999 555 0100")
		nothing = self.make_saved(None, self.address.name)

		self.run_patch()

		self.assertEqual(self.phone_of(typed), "+1 999 555 0100")
		self.assertFalse(self.phone_of(nothing))

	def test_another_kind_of_party_is_left_alone(self):
		supplier = self.make_saved(self.contact.name, self.address.name, party="Supplier")

		self.run_patch()

		self.assertFalse(self.phone_of(supplier))

	def test_the_patch_keeps_the_modified_date_and_can_run_twice(self):
		shipment = self.make_saved(self.contact.name, self.address.name)

		self.run_patch()
		self.run_patch()

		self.assertEqual(self.phone_of(shipment), "+1 212 555 0100")
		self.assertEqual(str(frappe.db.get_value("Shipment", shipment, "modified")), "2026-10-01 10:00:00")
