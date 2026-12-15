import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping import shipping
from easypost_shipping.tests.delivery_notes import make_delivery_note, mark_submitted
from easypost_shipping.tests.test_shipping import make_service_type, make_shipment
from easypost_shipping.tests.utils import mock_response, patch_easypost

STOCK_USER = "easypost-stock-user@example.com"


class TestShipmentChecks(IntegrationTestCase):
	"""The Shipment validate hook, the order id check and who can read the carrier catalog."""

	def setUp(self):
		frappe.db.savepoint("easypost_checks_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_checks_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		self.set_enabled(1)

	def test_valid_pickup_phone_passes(self):
		make_shipment(submit=False)

	def test_bad_pickup_phone_is_refused_and_escaped(self):
		shipment = make_shipment(submit=False)
		# Frappe refuses this value in the Contact form. A value from an import or the API may not be checked.
		frappe.db.set_value("Contact", shipment.pickup_contact_name, "phone", "<b>555</b>-0100")

		with self.assertRaises(frappe.ValidationError) as context:
			shipment.save()

		message = str(context.exception)
		self.assertIn("&lt;b&gt;", message)
		self.assertNotIn("<b>555", message)

	def test_tracking_status_needs_a_label(self):
		shipment = make_shipment(submit=False)
		shipment.tracking_status = "Delivered"

		with self.assertRaises(frappe.ValidationError) as context:
			shipment.save()

		self.assertIn("label", str(context.exception))

	def test_tracking_status_is_saved_after_the_label_is_bought(self):
		shipment = make_shipment(submit=False)
		shipment.update({"shipment_id": "order_1", "tracking_status": "In Transit"})
		shipment.save()

		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "tracking_status"), "In Transit")

	def test_a_status_that_was_there_before_is_not_refused(self):
		# Older Shipments may have one. The patch clears it, and a save must not fail before then.
		shipment = make_shipment(submit=False)
		shipment.db_set("tracking_status", "In Transit")
		shipment.reload()
		shipment.save()

	def test_checks_are_skipped_when_easypost_is_disabled(self):
		self.set_enabled(0)
		shipment = make_shipment(submit=False)
		frappe.db.set_value("Contact", shipment.pickup_contact_name, "phone", "555-0100")
		shipment.save()

	def test_checks_are_skipped_for_another_provider(self):
		shipment = make_shipment(submit=False)
		frappe.db.set_value("Contact", shipment.pickup_contact_name, "phone", "555-0100")
		shipment.service_provider = "Other Provider"
		shipment.save()

	def test_shipping_service_comes_from_the_first_delivery_note_that_has_one(self):
		make_service_type("USPS", "Priority")
		plain = mark_submitted(make_delivery_note())
		with_service = mark_submitted(make_delivery_note(shipping_service="USPS - Priority"))
		shipment = make_shipment(submit=False)
		shipment.set(
			"shipment_delivery_note",
			[{"delivery_note": plain.name}, {"delivery_note": with_service.name}],
		)
		shipment.save()

		self.assertEqual(shipment.shipping_service, "USPS - Priority")

	def test_malformed_order_id_is_refused_before_any_call(self):
		shipment = make_shipment()
		with patch_easypost(mock_response(200)) as request:
			for order_id in ("../carrier_accounts", "rate_123", "order_1/buy"):
				with self.assertRaises(frappe.ValidationError):
					shipping.create_shipment(shipment.name, order_id, "USPS", "Priority")

		request.assert_not_called()

	def test_stock_user_can_read_the_carrier_catalog(self):
		if not frappe.db.exists("User", STOCK_USER):
			frappe.get_doc(
				doctype="User", email=STOCK_USER, first_name="Stock", roles=[{"role": "Stock User"}]
			).insert()

		for doctype in ("Parcel Service", "Parcel Service Type"):
			self.assertTrue(frappe.has_permission(doctype, "read", user=STOCK_USER))
			self.assertFalse(frappe.has_permission(doctype, "write", user=STOCK_USER))

	def set_enabled(self, enabled: int):
		settings = frappe.get_single("EasyPost Settings")
		settings.update({"enabled": enabled, "use_test_environment": 1, "test_api_key": "EZTK_test"})
		with patch_easypost(mock_response(200)):
			settings.save()
