import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping import payloads, shipping
from easypost_shipping.tests.test_shipping import (
	RATES_ORDER,
	SERVICE_DATA,
	get_order,
	get_unbought_order,
	make_shipment,
)
from easypost_shipping.tests.utils import enable_easypost, mock_response, patch_easypost


class TestStaleRates(IntegrationTestCase):
	"""Buy Label refuses rates that were made before a detail of the label changed."""

	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		super().setUpClass()

	def setUp(self):
		frappe.db.savepoint("easypost_stale_rates_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_stale_rates_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		enable_easypost()
		self.shipment = make_shipment()

	def compare_rates(self):
		with patch_easypost(mock_response(200, RATES_ORDER)):
			shipping.fetch_shipping_rates(self.shipment.name)
		self.shipment.reload()

	def buy(self):
		with patch_easypost(
			mock_response(200, get_unbought_order(self.shipment.name)),
			mock_response(200, get_order(self.shipment.name)),
		) as request:
			shipping.create_shipment(self.shipment.name, **SERVICE_DATA)
		return request

	def test_the_rates_save_a_fingerprint_of_what_they_were_made_for(self):
		self.assertFalse(self.shipment.rates_fingerprint)

		self.compare_rates()

		settings = frappe.get_cached_doc("EasyPost Settings")
		expected = payloads.get_rate_fingerprint(*shipping.get_rate_request(self.shipment, settings), None)
		self.assertEqual(self.shipment.rates_fingerprint, expected)

	def test_rates_with_no_change_can_be_bought(self):
		self.compare_rates()

		self.buy()

		self.assertEqual(frappe.db.get_value("Shipment", self.shipment.name, "status"), "Booked")

	def test_rates_are_refused_when_the_label_address_changed_after_them(self):
		# The label prints the Shipping Label of the Shipment, so that is what must not change.
		self.compare_rates()
		frappe.db.set_value("Shipment", self.shipment.name, "ship_to_address_line1", "2 Other Street")

		with patch_easypost(mock_response(200)) as request:
			self.assertRaisesRegex(
				frappe.ValidationError,
				"changed after the rates",
				shipping.create_shipment,
				self.shipment.name,
				**SERVICE_DATA,
			)

		request.assert_not_called()

	def test_rates_are_refused_when_the_phone_changed_after_them(self):
		self.compare_rates()
		frappe.db.set_value("Shipment", self.shipment.name, "delivery_contact_phone", "+1 212 555 0199")

		with patch_easypost(mock_response(200)):
			self.assertRaisesRegex(
				frappe.ValidationError,
				"changed after the rates",
				shipping.create_shipment,
				self.shipment.name,
				**SERVICE_DATA,
			)

	def test_rates_are_refused_when_a_parcel_changed_after_them(self):
		self.compare_rates()
		frappe.db.set_value("Shipment Parcel", self.shipment.shipment_parcel[0].name, "weight", 9)

		with patch_easypost(mock_response(200)):
			self.assertRaisesRegex(
				frappe.ValidationError,
				"changed after the rates",
				shipping.create_shipment,
				self.shipment.name,
				**SERVICE_DATA,
			)

	def test_a_label_cannot_be_bought_without_rates(self):
		with patch_easypost(mock_response(200)) as request:
			self.assertRaisesRegex(
				frappe.ValidationError,
				"Compare the rates again",
				shipping.create_shipment,
				self.shipment.name,
				**SERVICE_DATA,
			)

		request.assert_not_called()

	def test_new_rates_after_a_change_can_be_bought(self):
		self.compare_rates()
		frappe.db.set_value("Address", self.shipment.delivery_address_name, "address_line1", "2 Other Street")

		self.compare_rates()
		self.buy()

		self.assertEqual(frappe.db.get_value("Shipment", self.shipment.name, "status"), "Booked")

	def test_a_change_that_is_not_on_the_label_does_not_matter(self):
		# The pickup date, the Value of Goods and the description are never sent to EasyPost.
		self.compare_rates()
		frappe.db.set_value(
			"Shipment", self.shipment.name, {"value_of_goods": 999, "description_of_content": "Other"}
		)
		self.shipment.reload()

		self.buy()

		self.assertEqual(frappe.db.get_value("Shipment", self.shipment.name, "status"), "Booked")


class TestFieldsOfAnAmendedShipment(IntegrationTestCase):
	def test_an_amended_shipment_starts_without_a_label_and_without_what_belongs_to_it(self):
		meta = frappe.get_meta("Shipment")

		for fieldname in (
			"label_billed_to",
			"rates_fingerprint",
			"refund_status",
			"shipment_id",
			"awb_number",
		):
			self.assertEqual(meta.get_field(fieldname).no_copy, 1, fieldname)

	def test_who_pays_is_copied_to_an_amended_shipment(self):
		meta = frappe.get_meta("Shipment")

		for fieldname in ("bill_shipping_to", "customer_shipping_account", "shipping_service"):
			self.assertEqual(meta.get_field(fieldname).no_copy, 0, fieldname)

	def test_the_shipping_service_is_locked_once_the_label_is_bought(self):
		field = frappe.get_meta("Shipment").get_field("shipping_service")

		self.assertEqual(field.read_only_depends_on, "eval:doc.shipment_id")
