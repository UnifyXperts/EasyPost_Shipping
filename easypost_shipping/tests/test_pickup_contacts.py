from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from easypost_shipping.easypost_shipping import pickup_contacts
from easypost_shipping.easypost_shipping.pickup_contacts import set_default_pickup_contact
from easypost_shipping.tests.delivery_notes import COMPANY, make_customer
from easypost_shipping.tests.test_shipping import make_address, make_contact
from easypost_shipping.tests.utils import mock_response, patch_easypost

DESK = "easypost-pickup-desk@example.com"
OTHER = "easypost-pickup-other@example.com"
NO_ACCESS_USER = "easypost-pickup-no-access@example.com"


class TestDefaultPickupContact(IntegrationTestCase):
	"""A new Shipment that picks up from the company gets the Default Pickup Contact, however it is made."""

	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		super().setUpClass()

	def setUp(self):
		frappe.db.savepoint("easypost_pickup_contacts_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_pickup_contacts_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		self.addCleanup(frappe.set_user, "Administrator")

		make_user(DESK, "Pickup", "Desk", phone="+15125550100")
		make_user(OTHER, "Other", "Person", phone="+15125550101")
		self.set_default(DESK)

	def set_default(self, user: str | None):
		frappe.db.set_single_value("EasyPost Settings", "default_pickup_contact", user)
		frappe.clear_document_cache("EasyPost Settings", "EasyPost Settings")

	def new_shipment(self, person: str | None = "Administrator", **values):
		shipment = frappe.new_doc("Shipment")
		shipment.update({"pickup_from_type": "Company", "pickup_contact_person": person, **values})
		return shipment

	def test_the_contact_that_erpnext_fills_in_is_replaced(self):
		# ERPNext sets the logged-in user, in a new Shipment and in Create > Shipment of a Delivery Note.
		shipment = self.new_shipment(person="Administrator", pickup_contact_email="admin@example.com")

		set_default_pickup_contact(shipment)

		self.assertEqual(shipment.pickup_contact_person, DESK)
		self.assertEqual(shipment.pickup_contact_email, DESK)
		self.assertEqual(shipment.pickup_contact, f"Pickup Desk<br>{DESK}<br>+15125550100")

	def test_an_empty_contact_is_filled(self):
		shipment = self.new_shipment(person=None)

		set_default_pickup_contact(shipment)

		self.assertEqual(shipment.pickup_contact_person, DESK)

	def test_a_contact_picked_by_hand_stays(self):
		shipment = self.new_shipment(person=OTHER)

		set_default_pickup_contact(shipment)

		self.assertEqual(shipment.pickup_contact_person, OTHER)

	def test_the_text_of_the_default_contact_is_made_again_when_it_is_already_set(self):
		shipment = self.new_shipment(person=DESK, pickup_contact="Someone else<br>old@example.com")

		set_default_pickup_contact(shipment)

		self.assertEqual(shipment.pickup_contact, f"Pickup Desk<br>{DESK}<br>+15125550100")

	def test_a_saved_shipment_keeps_its_contact(self):
		shipment = self.new_shipment(person="Administrator")
		shipment.set("__islocal", False)  # a Shipment that is in the database

		set_default_pickup_contact(shipment)

		self.assertEqual(shipment.pickup_contact_person, "Administrator")

	def test_a_pickup_from_a_customer_has_no_pickup_contact_person(self):
		shipment = self.new_shipment(person=None, pickup_from_type="Customer")

		set_default_pickup_contact(shipment)

		self.assertFalse(shipment.pickup_contact_person)

	def test_nothing_changes_without_a_default(self):
		self.set_default(None)
		shipment = self.new_shipment(person="Administrator")

		set_default_pickup_contact(shipment)

		self.assertEqual(shipment.pickup_contact_person, "Administrator")

	def test_a_disabled_default_is_ignored_with_an_alert(self):
		frappe.db.set_value("User", DESK, "enabled", 0)
		shipment = self.new_shipment(person="Administrator")

		with patch("frappe.msgprint") as msgprint:
			set_default_pickup_contact(shipment)

		self.assertEqual(shipment.pickup_contact_person, "Administrator")
		self.assertIn("missing or disabled", msgprint.call_args.args[0])

	def test_a_phone_is_taken_from_the_mobile_number_when_there_is_none(self):
		frappe.db.set_value("User", DESK, {"phone": None, "mobile_no": "+15125550199"})
		shipment = self.new_shipment(person=None)

		set_default_pickup_contact(shipment)

		self.assertTrue(shipment.pickup_contact.endswith("+15125550199"))

	def test_html_in_a_name_is_escaped(self):
		frappe.db.set_value("User", DESK, "full_name", "<b>Pickup</b> Desk")
		shipment = self.new_shipment(person=None)

		set_default_pickup_contact(shipment)

		self.assertTrue(shipment.pickup_contact.startswith("&lt;b&gt;Pickup&lt;/b&gt; Desk<br>"))

	def test_a_shipment_that_is_inserted_gets_the_contact(self):
		shipment = make_company_shipment("Administrator")

		self.assertEqual(shipment.pickup_contact_person, DESK)
		self.assertEqual(frappe.db.get_value("Shipment", shipment.name, "pickup_contact_person"), DESK)

	def test_the_form_gets_the_default(self):
		self.assertEqual(pickup_contacts.get_default_pickup_contact(), DESK)

		self.set_default(None)
		self.assertIsNone(pickup_contacts.get_default_pickup_contact())

	def test_a_user_who_cannot_create_a_shipment_does_not_get_the_default(self):
		make_user(NO_ACCESS_USER, "No", "Access")
		frappe.set_user(NO_ACCESS_USER)

		self.assertRaises(frappe.PermissionError, pickup_contacts.get_default_pickup_contact)


class TestDefaultPickupContactSetting(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		cls.addClassCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		super().setUpClass()

	def setUp(self):
		frappe.db.savepoint("easypost_pickup_setting_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_pickup_setting_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")

	def save_with(self, user: str):
		settings = frappe.get_single("EasyPost Settings")
		settings.default_pickup_contact = user
		with patch_easypost(mock_response(200)):
			settings.save()

	def test_a_user_with_a_name_email_and_phone_is_accepted(self):
		make_user(DESK, "Pickup", "Desk", phone="+15125550100")

		self.save_with(DESK)

		self.assertEqual(frappe.db.get_single_value("EasyPost Settings", "default_pickup_contact"), DESK)

	def test_a_disabled_user_is_refused(self):
		make_user(DESK, "Pickup", "Desk", phone="+15125550100", enabled=0)

		self.assertRaisesRegex(frappe.ValidationError, "is disabled", self.save_with, DESK)

	def test_a_user_without_a_phone_is_accepted_with_an_alert(self):
		make_user(DESK, "Pickup", "Desk")

		self.save_with(DESK)

		self.assertEqual(frappe.db.get_single_value("EasyPost Settings", "default_pickup_contact"), DESK)

	def test_the_contact_can_be_cleared(self):
		make_user(DESK, "Pickup", "Desk", phone="+15125550100")
		self.save_with(DESK)

		self.save_with("")

		self.assertFalse(frappe.db.get_single_value("EasyPost Settings", "default_pickup_contact"))


def make_user(email: str, first_name: str, last_name: str = "", **values):
	if frappe.db.exists("User", email):
		frappe.db.set_value("User", email, {"enabled": 1, **values})
		return
	frappe.get_doc(
		doctype="User",
		email=email,
		first_name=first_name,
		last_name=last_name,
		send_welcome_email=0,
		**values,
	).insert()


def make_company_shipment(person: str):
	return frappe.get_doc(
		doctype="Shipment",
		pickup_from_type="Company",
		pickup_company=COMPANY,
		pickup_address_name=make_address("_Test EP Pickup", "Austin", "TX", "78701", company=COMPANY).name,
		pickup_contact_person=person,
		delivery_to_type="Customer",
		delivery_customer=make_customer(),
		delivery_address_name=make_address(
			"_Test EP Delivery", "New York", "NY", "10001", make_customer()
		).name,
		delivery_contact_name=make_contact("Delivery", "Person", "+1 212 555 0100", make_customer()).name,
		value_of_goods=100,
		pickup_date=today(),
		pickup_from="09:00",
		pickup_to="17:00",
		description_of_content="Test parcel",
		shipment_parcel=[{"length": 30, "width": 20, "height": 10, "weight": 1, "count": 1}],
	).insert()
