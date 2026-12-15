# Copyright (c) 2026, UnifyXperts and contributors
# See license.txt

import frappe
from frappe.tests import IntegrationTestCase

from easypost_shipping.easypost_shipping.doctype.parcel_service_type.parcel_service_type import (
	get_enabled_services,
)
from easypost_shipping.easypost_shipping.utils import mark_preferred


class TestParcelServiceType(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.get_doc(doctype="Parcel Service", parcel_service_name="_Test EP Carrier").insert()
		cls.service_type = frappe.get_doc(
			doctype="Parcel Service Type",
			parcel_service="_Test EP Carrier",
			parcel_service_type="Ground",
			parcel_service_type_alias=[{"parcel_type_alias": "GroundAdvantage"}],
		).insert()
		frappe.get_doc(
			doctype="Parcel Service Type",
			parcel_service="_Test EP Carrier",
			parcel_service_type="Express",
			enabled=0,
		).insert()

	def test_alias_rows_get_the_parcel_service(self):
		self.assertEqual(self.service_type.parcel_service_type_alias[0].parcel_service, "_Test EP Carrier")

	def test_enabled_services_include_aliases_and_skip_disabled(self):
		services = get_enabled_services("_Test EP Carrier")
		self.assertEqual(services, {("_test ep carrier", "Ground"), ("_test ep carrier", "GroundAdvantage")})

	def test_preferred_service_types_are_marked(self):
		self.service_type.db_set("show_in_preferred_services_list", 1)
		prices = [
			frappe._dict(carrier="_Test EP Carrier", service_name="GroundAdvantage"),
			frappe._dict(carrier="_Test EP Carrier", service_name="Express"),
		]

		mark_preferred(prices)

		self.assertEqual([price.get("is_preferred") for price in prices], [1, None])
