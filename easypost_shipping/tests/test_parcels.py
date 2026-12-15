from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping.parcels import get_parcels
from easypost_shipping.tests.delivery_notes import make_delivery_note, make_item, make_packing_slip
from easypost_shipping.tests.utils import mock_response, patch_easypost

NO_ACCESS_USER = "easypost-no-access@example.com"
STOCK_MANAGER = "easypost-stock-manager@example.com"
TEMPLATE = "_Test EP Box"


def make_template() -> str:
	"""A 12 x 10 x 8 box that weighs 1.5 empty, in the settings units."""
	if not frappe.db.exists("Shipment Parcel Template", TEMPLATE):
		frappe.get_doc(
			doctype="Shipment Parcel Template",
			parcel_template_name=TEMPLATE,
			length=12,
			width=10,
			height=8,
			weight=1.5,
		).insert()
	return TEMPLATE


class TestGetParcels(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("easypost_parcels_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_parcels_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		self.addCleanup(frappe.set_user, "Administrator")
		with patch_easypost(mock_response(200)):
			settings = frappe.get_single("EasyPost Settings")
			settings.update(
				{"parcel_weight_uom": "Pound", "parcel_length_uom": "Inch", "box_tare_weight": 0.5}
			)
			settings.save()

	def test_without_packing_slips_one_parcel_holds_all_item_weight_plus_tare(self):
		note = make_delivery_note(qty=3)  # 3 x 2 lb

		parcels = get_parcels([note.name])

		self.assertEqual(parcels, [{"weight": 6.5, "length": 0, "width": 0, "height": 0, "count": 1}])

	def test_item_weight_is_converted_to_the_settings_unit(self):
		make_item(weight_per_unit=1, weight_uom="KG")
		note = make_delivery_note(qty=2)  # 2 kg = 4.41 lb

		self.assertEqual(get_parcels([note.name])[0]["weight"], round(2 * 35.27396195 / 16 + 0.5, 2))

	def test_items_without_weight_are_named_in_an_alert(self):
		make_item(weight_per_unit=0, weight_uom=None)
		note = make_delivery_note()

		with patch.object(frappe, "msgprint") as msgprint:
			parcels = get_parcels([note.name])

		self.assertEqual(parcels[0]["weight"], 0.5)
		self.assertIn("_Test EP Item", msgprint.call_args.args[0])

	def test_packing_slip_gross_weight_is_used_as_is(self):
		note = make_delivery_note()
		make_packing_slip(note, gross_weight=7.25)

		self.assertEqual(get_parcels([note.name])[0]["weight"], 7.25)

	def test_packing_slip_net_weight_gets_the_tare(self):
		note = make_delivery_note()
		slip = make_packing_slip(note)

		self.assertEqual(get_parcels([note.name])[0]["weight"], round(slip.net_weight_pkg + 0.5, 2))

	def test_weight_without_uom_is_refused(self):
		make_item(weight_per_unit=2, weight_uom=None)
		note = make_delivery_note()
		frappe.db.set_value("Delivery Note Item", note.items[0].name, {"total_weight": 6, "weight_uom": None})

		self.assertRaisesRegex(frappe.ValidationError, "no Weight UOM", get_parcels, [note.name])

	def test_parcel_template_gives_the_size_and_the_empty_box_weight(self):
		note = make_delivery_note(qty=3)  # 3 x 2 lb
		template = make_template()

		parcels = get_parcels([note.name], parcel_template=template)

		# The template weight (1.5) replaces Box Tare Weight (0.5).
		self.assertEqual(parcels, [{"weight": 7.5, "length": 12, "width": 10, "height": 8, "count": 1}])

	def test_parcel_template_size_on_every_packing_slip_parcel(self):
		note = make_delivery_note()
		make_packing_slip(note)

		parcel = get_parcels([note.name], parcel_template=make_template())[0]

		self.assertEqual((parcel["length"], parcel["width"], parcel["height"]), (12, 10, 8))
		self.assertEqual(parcel["weight"], 7.5)

	def test_stock_manager_can_use_a_template_it_can_only_select(self):
		note = make_delivery_note(qty=3)
		template = make_template()
		if not frappe.db.exists("User", STOCK_MANAGER):
			frappe.get_doc(
				doctype="User", email=STOCK_MANAGER, first_name="Stock", roles=[{"role": "Stock Manager"}]
			).insert()
		frappe.set_user(STOCK_MANAGER)

		self.assertEqual(get_parcels([note.name], parcel_template=template)[0]["length"], 12)

	def test_user_without_read_access_is_refused(self):
		note = make_delivery_note()
		if not frappe.db.exists("User", NO_ACCESS_USER):
			frappe.get_doc(doctype="User", email=NO_ACCESS_USER, first_name="No Access").insert()
		frappe.set_user(NO_ACCESS_USER)

		self.assertRaises(frappe.PermissionError, get_parcels, [note.name])
