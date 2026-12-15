# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import frappe
from frappe.apps import get_apps
from frappe.tests import IntegrationTestCase

APP = "easypost_shipping"
USER = "easypost-apps-screen@example.com"


class TestAppsScreen(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def test_a_user_who_can_read_the_settings_sees_the_app(self):
		apps = {app["name"]: app for app in get_apps()}
		self.assertEqual(apps[APP]["logo"], "/assets/easypost_shipping/images/logo.svg")
		self.assertEqual(apps[APP]["route"], "/desk/easypost-settings")

	def test_a_user_who_cannot_read_the_settings_does_not_see_the_app(self):
		if not frappe.db.exists("User", USER):
			frappe.get_doc(
				doctype="User", email=USER, first_name="Apps Screen", send_welcome_email=0
			).insert()
		frappe.set_user(USER)
		self.assertNotIn(APP, [app["name"] for app in get_apps()])
