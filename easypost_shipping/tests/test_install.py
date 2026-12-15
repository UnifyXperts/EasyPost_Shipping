from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping import install


class TestInstall(IntegrationTestCase):
	"""Install must work on a site that does not have the Pound and Inch UOMs."""

	def setUp(self):
		frappe.db.savepoint("easypost_install_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_install_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")

	def test_settings_have_no_link_defaults(self):
		# Frappe saves each Single on install and checks its links. A default UOM that the site
		# does not have stops the install.
		meta = frappe.get_meta("EasyPost Settings")
		for field in meta.fields:
			if field.fieldtype == "Link":
				self.assertFalse(field.default, f"{field.fieldname} has a default")

	def test_empty_units_are_filled_when_the_uoms_exist(self):
		self.clear_units()
		install.set_default_units()

		self.assertEqual(self.units(), ("Pound", "Inch"))

	def test_units_stay_empty_when_the_site_has_no_such_uom(self):
		self.clear_units()
		with patch.object(install.frappe.db, "exists", return_value=False):
			install.set_default_units()

		self.assertFalse(any(self.units()))

	def test_units_that_are_set_are_kept(self):
		frappe.db.set_single_value("EasyPost Settings", "parcel_weight_uom", "Kg")
		install.set_default_units()

		self.assertEqual(self.units()[0], "Kg")

	def clear_units(self):
		for fieldname in install.DEFAULT_UNITS:
			frappe.db.set_single_value("EasyPost Settings", fieldname, None)

	def units(self):
		get = frappe.db.get_single_value
		return get("EasyPost Settings", "parcel_weight_uom"), get("EasyPost Settings", "parcel_length_uom")
