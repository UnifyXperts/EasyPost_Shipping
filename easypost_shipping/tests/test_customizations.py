import json
from pathlib import Path

import frappe
from frappe import scrub
from frappe.tests import IntegrationTestCase, UnitTestCase

from easypost_shipping.easypost_shipping.tracking_statuses import TRACKING_STATUS_OPTIONS
from easypost_shipping.install import MODULE

CUSTOM_FOLDER = Path(__file__).parent.parent / "easypost_shipping" / "custom"


def read_files() -> dict[str, dict]:
	return {path.name: json.loads(path.read_text()) for path in sorted(CUSTOM_FOLDER.glob("*.json"))}


class TestCustomizationFiles(UnitTestCase):
	"""The customizations are files in custom/, which migrate syncs. These checks keep them that way."""

	def test_there_are_files_for_the_doctypes_this_app_changes(self):
		self.assertEqual(
			{data["doctype"] for data in read_files().values()},
			{
				"Address",
				"Delivery Note",
				"Quotation",
				"Sales Invoice",
				"Sales Order",
				"Shipment",
				"Shipment Delivery Note",
				"Shipment Parcel",
				"Shipment Parcel Template",
			},
		)

	def test_each_file_is_named_after_its_doctype_and_syncs_on_migrate(self):
		for name, data in read_files().items():
			self.assertEqual(name, scrub(data["doctype"]) + ".json")
			self.assertEqual(data["sync_on_migrate"], 1, name)

	def test_each_custom_field_and_property_setter_belongs_to_this_module(self):
		# The export filter keeps only records with the module, so one without it is lost on the next export.
		for name, data in read_files().items():
			for field in data["custom_fields"]:
				self.assertEqual(field["module"], MODULE, f"{name}: {field['fieldname']}")
				self.assertEqual(field["dt"], data["doctype"])
			for setter in data["property_setters"]:
				self.assertEqual(setter["module"], MODULE, f"{name}: {setter['name']}")
				self.assertEqual(setter["doc_type"], data["doctype"])

	def test_the_tracking_status_options_are_the_statuses_in_the_code(self):
		setters = {
			(s["field_name"], s["property"]): s["value"]
			for s in read_files()["shipment.json"]["property_setters"]
		}

		self.assertEqual(setters["tracking_status", "options"], TRACKING_STATUS_OPTIONS)
		self.assertEqual(setters["tracking_status", "read_only"], "1")


class TestSyncedCustomizations(IntegrationTestCase):
	"""What migrate made from the files, as the forms see it."""

	def test_tracking_status_is_set_by_easypost_only(self):
		field = frappe.get_meta("Shipment").get_field("tracking_status")

		self.assertEqual(field.read_only, 1)
		self.assertEqual(field.depends_on, "eval:doc.shipment_id")
		self.assertEqual(field.options, TRACKING_STATUS_OPTIONS)

	def test_the_fields_of_this_app_are_on_the_forms(self):
		for doctype, fieldname in (
			("Shipment", "custom_sales_order"),
			("Shipment", "shipping_service"),
			("Shipment Parcel Template", "easypost_template_units"),
			("Sales Order", "shipping_service"),
			("Delivery Note", "tracking_number"),
			("Address", "is_residential"),
			("Sales Order", "customer_shipping_account"),
			("Delivery Note", "bill_shipping_to"),
			("Shipment", "bill_shipping_to"),
			("Shipment", "label_billed_to"),
			("Shipment", "rates_fingerprint"),
			("Shipment", "refund_status"),
			("Shipment", "shipment_items"),
			("Shipment Item", "item_code"),
		):
			self.assertTrue(frappe.get_meta(doctype).has_field(fieldname), f"{doctype}: {fieldname}")

	def test_size_labels_have_no_unit(self):
		self.assertEqual(frappe.get_meta("Shipment Parcel").get_field("length").label, "Length")
		self.assertEqual(frappe.get_meta("Shipment").get_field("total_weight").label, "Total Weight")

	def test_the_shipment_cannot_change_who_pays_after_the_label_is_bought(self):
		for fieldname in ("bill_shipping_to", "customer_shipping_account"):
			field = frappe.get_meta("Shipment").get_field(fieldname)
			self.assertEqual(field.read_only_depends_on, "eval:doc.shipment_id", fieldname)

	def test_the_delivery_note_table_has_a_section_of_its_own(self):
		names = [f.fieldname for f in frappe.get_meta("Shipment").fields]
		start, end = names.index("delivery_notes_section"), names.index("parcels_section")

		self.assertEqual(
			names[start:end],
			[
				"delivery_notes_section",
				"shipment_delivery_note",
				"shipment_items",
				"custom_sales_order",
				"sales_order_column",
				"custom_customer_po",
				"custom_marketplace_order_id",
			],
		)


class TestDeliveryNoteLabelFields(IntegrationTestCase):
	"""The label fields of a Delivery Note belong to its own label. A copy of the note, or a Shipment made from it, must not take them."""

	FIELDS = (
		"delivery_type",
		"parcel_service",
		"parcel_service_type",
		"tracking_number",
		"tracking_url",
		"tracking_status",
		"tracking_status_info",
	)

	def setUp(self):
		frappe.db.savepoint("easypost_note_label_fields_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_note_label_fields_test")

	def test_the_label_fields_are_not_copied(self):
		meta = frappe.get_meta("Delivery Note")
		for fieldname in self.FIELDS:
			self.assertEqual(meta.get_field(fieldname).no_copy, 1, fieldname)

		# What the customer chose for the order is copied.
		for fieldname in ("shipping_service", "bill_shipping_to", "customer_shipping_account"):
			self.assertEqual(meta.get_field(fieldname).no_copy, 0, fieldname)

	def test_a_duplicate_of_a_note_with_a_label_has_no_label_data(self):
		from easypost_shipping.tests.delivery_notes import make_delivery_note

		note = make_delivery_note()
		note.update({field: "arrived_at_destination" for field in self.FIELDS})

		# Duplicate in the form copies a document this way. The default, ignore_no_copy=True, copies every field.
		copy = frappe.copy_doc(note, ignore_no_copy=False)

		for fieldname in self.FIELDS:
			self.assertFalse(copy.get(fieldname), fieldname)


class TestTrackingNumberFields(IntegrationTestCase):
	"""A Shipment with many parcels has many tracking numbers, so the fields that hold them have no length limit."""

	def test_the_tracking_numbers_are_long_text(self):
		self.assertEqual(frappe.get_meta("Shipment").get_field("awb_number").fieldtype, "Small Text")
		self.assertEqual(
			frappe.get_meta("Delivery Note").get_field("tracking_number").fieldtype, "Small Text"
		)

	def test_the_tracking_numbers_of_many_parcels_can_be_saved(self):
		frappe.db.savepoint("easypost_long_awb_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_long_awb_test")
		shipment = frappe.new_doc("Shipment")
		shipment.update({"delivery_to_type": "Customer"})
		shipment.set_new_name()
		shipment.db_insert()
		numbers = ", ".join(f"7949091575{index:02d}" for index in range(30))

		shipment.db_set("awb_number", numbers)

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "awb_number"), numbers)


class TestShipmentListColumns(IntegrationTestCase):
	def test_the_list_shows_the_order_and_the_tracking_without_delivery_to(self):
		columns = [f.fieldname for f in frappe.get_meta("Shipment").fields if f.in_list_view]

		self.assertNotIn("delivery_to", columns)
		for fieldname in (
			"custom_sales_order",
			"custom_customer_po",
			"custom_marketplace_order_id",
			"awb_number",
		):
			self.assertIn(fieldname, columns)
