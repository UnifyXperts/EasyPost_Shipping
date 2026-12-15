import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase

from easypost_shipping.easypost_shipping import customer_accounts, shipping
from easypost_shipping.easypost_shipping.customer_accounts import (
	COMPANY_ACCOUNT,
	CUSTOMER_ACCOUNT,
	MODE_BLOCKED,
	MODE_COMPANY,
	MODE_CONFIRM,
	MODE_CUSTOMER,
	check_can_buy,
	get_billing_plan,
	validate_customer_account,
)
from easypost_shipping.easypost_shipping.logs import redact_accounts
from easypost_shipping.easypost_shipping.payloads import payment_matches
from easypost_shipping.tests.delivery_notes import make_customer, make_delivery_note
from easypost_shipping.tests.test_shipping import make_service_type, make_shipment
from easypost_shipping.tests.utils import make_rates_current, mock_response, patch_easypost

NUMBER = "123456789"
PAYMENT = {"type": "RECEIVER", "account": NUMBER, "postal_code": "80234", "country": "US"}
RATES = [
	{
		"id": "rate_fedex",
		"carrier": "FedEx",
		"service": "FEDEX_GROUND",
		"rate": "11.00",
		"currency": "USD",
		"carrier_account_id": "ca_fedex_own",
	},
	{
		"id": "rate_usps",
		"carrier": "USPS",
		"service": "Priority",
		"rate": "9.10",
		"currency": "USD",
		"carrier_account_id": "ca_usps_easypost",
	},
]


class CustomerAccountCase(IntegrationTestCase):
	"""A submitted Shipment of a customer who pays with a FedEx account of their own."""

	@classmethod
	def setUpClass(cls):
		# Registered before the rollback that super() adds, so it runs after it.
		cls.addClassCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		super().setUpClass()

	def setUp(self):
		frappe.db.savepoint("easypost_customer_accounts_test")
		self.addCleanup(frappe.db.rollback, save_point="easypost_customer_accounts_test")
		self.addCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		self.addCleanup(frappe.set_user, "Administrator")

		make_service_type("FedEx", "FEDEX_GROUND")
		make_service_type("USPS", "Priority")
		self.configure()
		self.customer = make_customer()
		self.account = make_account(self.customer)
		self.shipment = make_shipment()
		self.shipment.db_set(
			{
				"delivery_customer": self.customer,
				"bill_shipping_to": CUSTOMER_ACCOUNT,
				"customer_shipping_account": self.account.name,
			}
		)

	def configure(
		self, bill: int = 1, fallback: str = "Block", fedex_bills_receiver: int = 1, own: str = "carrier"
	):
		"""EasyPost Settings with a FedEx account of the given billing type and an EasyPost USPS account."""
		with patch_easypost(mock_response(200)):
			settings = frappe.get_single("EasyPost Settings")
			settings.update(
				{
					"enabled": 1,
					"use_test_environment": 1,
					"test_api_key": "EZTK_test",
					"parcel_weight_uom": "Kg",
					"parcel_length_uom": "Centimeter",
					"label_size": "4x6",
					"bill_customer_accounts": bill,
					"customer_account_fallback": fallback,
				}
			)
			settings.set(
				"carrier_accounts",
				[
					{
						"carrier": "FedEx",
						"carrier_account_id": "ca_fedex_own",
						"billing_type": own,
						"enabled": 1,
					},
					{
						"carrier": "USPS",
						"carrier_account_id": "ca_usps_easypost",
						"billing_type": "easypost",
						"enabled": 1,
					},
				],
			)
			settings.save()
		frappe.db.set_value("Parcel Service", "FedEx", "receiver_billing", fedex_bills_receiver)


class TestBillingPlan(CustomerAccountCase):
	def test_an_order_for_the_company_account_is_billed_to_the_company(self):
		self.shipment.db_set("bill_shipping_to", COMPANY_ACCOUNT)

		plan = get_billing_plan(self.shipment)

		self.assertEqual(plan.mode, MODE_COMPANY)
		self.assertIsNone(plan.payment)

	def test_the_customer_is_billed_when_the_app_can_do_it(self):
		plan = get_billing_plan(self.shipment)

		self.assertEqual(plan.mode, MODE_CUSTOMER)
		self.assertEqual(plan.payment, PAYMENT)
		self.assertIn("ending 6789", plan.message)

	def test_billing_is_blocked_while_the_setting_is_off(self):
		self.configure(bill=0)

		plan = get_billing_plan(self.shipment)

		self.assertEqual(plan.mode, MODE_BLOCKED)
		self.assertIn("off in EasyPost Settings", plan.message)
		self.assertIn("Add Label Made Elsewhere", plan.message)
		self.assertIsNone(plan.payment)

	def test_billing_is_blocked_for_a_carrier_that_is_not_allowed(self):
		self.configure(fedex_bills_receiver=0)

		plan = get_billing_plan(self.shipment)

		self.assertEqual(plan.mode, MODE_BLOCKED)
		self.assertIn("does not bill customer accounts", plan.message)

	def test_billing_is_blocked_without_an_account_of_your_own(self):
		self.configure(own="easypost")

		plan = get_billing_plan(self.shipment)

		self.assertEqual(plan.mode, MODE_BLOCKED)
		self.assertIn("no account of your own for FedEx", plan.message)

	def test_a_customer_name_with_html_is_escaped_in_the_refusal(self):
		self.configure(bill=0)
		frappe.db.set_value("Customer", self.customer, "customer_name", "<b>Tate</b>")

		with self.assertRaises(frappe.ValidationError) as context:
			check_can_buy(get_billing_plan(self.shipment), "FedEx", False)

		self.assertIn("&lt;b&gt;Tate&lt;/b&gt;", str(context.exception))
		self.assertNotIn("<b>Tate", str(context.exception))

	def test_the_warn_setting_asks_for_a_confirmation_instead(self):
		self.configure(bill=0, fallback="Warn")

		plan = get_billing_plan(self.shipment)

		self.assertEqual(plan.mode, MODE_CONFIRM)
		self.assertRaises(frappe.ValidationError, check_can_buy, plan, "FedEx", False)
		check_can_buy(plan, "FedEx", True)

	def test_a_blocked_plan_cannot_be_confirmed(self):
		self.configure(bill=0)

		plan = get_billing_plan(self.shipment)

		self.assertRaises(frappe.ValidationError, check_can_buy, plan, "FedEx", True)

	def test_the_customer_pays_only_for_the_carrier_of_the_account(self):
		plan = get_billing_plan(self.shipment)

		self.assertRaisesRegex(
			frappe.ValidationError, "Choose a FedEx service", check_can_buy, plan, "UPS", False
		)
		check_can_buy(plan, "fedex", False)

	def test_a_shipping_service_of_another_carrier_is_refused(self):
		make_service_type("UPS", "Ground")
		self.shipment.db_set("shipping_service", "UPS - Ground")

		self.assertRaisesRegex(
			frappe.ValidationError, "account is for FedEx", get_billing_plan, self.shipment
		)

	def test_the_account_of_another_customer_is_refused(self):
		other = frappe.get_doc(
			doctype="Customer",
			customer_name="_Test EP Other",
			customer_group="Commercial",
			territory="Rest Of The World",
		).insert()
		self.shipment.db_set("delivery_customer", other.name)

		self.assertRaisesRegex(frappe.ValidationError, "belongs to", get_billing_plan, self.shipment)

	def test_a_disabled_account_is_refused(self):
		frappe.db.set_value("Customer Shipping Account", self.account.name, "disabled", 1)

		self.assertRaisesRegex(frappe.ValidationError, "is disabled", get_billing_plan, self.shipment)

	def test_an_order_for_a_customer_account_needs_the_account(self):
		self.shipment.db_set("customer_shipping_account", None)

		self.assertRaises(frappe.ValidationError, get_billing_plan, self.shipment)

	def test_the_form_gets_the_mode_and_the_text(self):
		status = customer_accounts.get_billing_status(self.shipment.name)

		self.assertEqual(status["mode"], MODE_CUSTOMER)
		self.assertIn("ending 6789", status["message"])


class TestDefaultAccount(CustomerAccountCase):
	def test_a_new_document_takes_the_default_account_of_the_customer(self):
		self.account.db_set("is_default", 1)
		shipment = frappe.new_doc("Shipment")
		shipment.delivery_customer = self.customer

		validate_customer_account(shipment)

		self.assertEqual(shipment.bill_shipping_to, CUSTOMER_ACCOUNT)
		self.assertEqual(shipment.customer_shipping_account, self.account.name)

	def test_a_customer_without_a_default_pays_nothing(self):
		shipment = frappe.new_doc("Shipment")
		shipment.delivery_customer = self.customer

		validate_customer_account(shipment)

		self.assertEqual(shipment.bill_shipping_to, COMPANY_ACCOUNT)
		self.assertFalse(shipment.customer_shipping_account)

	def test_the_account_of_the_delivery_note_comes_before_the_default(self):
		note = make_delivery_note()
		other = make_account(self.customer, number="987654321")
		frappe.db.set_value(
			"Delivery Note",
			note.name,
			{"bill_shipping_to": CUSTOMER_ACCOUNT, "customer_shipping_account": other.name},
		)
		self.account.db_set("is_default", 1)
		shipment = frappe.new_doc("Shipment")
		shipment.delivery_customer = self.customer
		shipment.append("shipment_delivery_note", {"delivery_note": note.name})

		validate_customer_account(shipment)

		self.assertEqual(shipment.customer_shipping_account, other.name)

	def test_a_choice_of_the_company_account_stays(self):
		self.account.db_set("is_default", 1)
		shipment = frappe.new_doc("Shipment")
		shipment.delivery_customer = self.customer
		shipment.update({"bill_shipping_to": COMPANY_ACCOUNT, "customer_shipping_account": self.account.name})

		validate_customer_account(shipment)

		self.assertEqual(shipment.bill_shipping_to, COMPANY_ACCOUNT)
		self.assertFalse(shipment.customer_shipping_account)

	def test_the_form_gets_the_default_when_the_customer_changes(self):
		self.account.db_set("is_default", 1)

		values = customer_accounts.get_default_account(self.customer)

		self.assertEqual(
			values, {"bill_shipping_to": CUSTOMER_ACCOUNT, "customer_shipping_account": self.account.name}
		)

	def test_a_sales_order_checks_its_account_when_it_is_saved(self):
		order = frappe.new_doc("Sales Order")
		order.update(
			{
				"customer": self.customer,
				"bill_shipping_to": CUSTOMER_ACCOUNT,
				"customer_shipping_account": self.account.name,
				"shipping_service": "FedEx - FEDEX_GROUND",
			}
		)
		validate_customer_account(order)

		make_service_type("UPS", "Ground")
		order.shipping_service = "UPS - Ground"
		self.assertRaises(frappe.ValidationError, validate_customer_account, order)


class TestCustomerShippingAccount(CustomerAccountCase):
	def test_the_account_shows_only_its_last_digits(self):
		self.assertEqual(self.account.last_digits, "6789")
		self.assertIn("****6789", self.account.title)
		self.assertEqual(self.account.get_password("account_number"), NUMBER)

	def test_spaces_and_dashes_are_taken_out_of_the_number(self):
		account = make_account(self.customer, number="12 34-56 78")

		self.assertEqual(account.get_password("account_number"), "12345678")

	def test_a_number_that_is_not_valid_is_refused(self):
		for number in ("123", "12 34 <b>", "1" * 21):
			with self.assertRaises(frappe.ValidationError, msg=number):
				make_account(self.customer, number=number)

	def test_a_customer_has_one_default_account(self):
		first = make_account(self.customer, number="111111", is_default=1)
		second = make_account(self.customer, number="222222", is_default=1)

		self.assertEqual(frappe.db.get_value("Customer Shipping Account", first.name, "is_default"), 0)
		self.assertEqual(frappe.db.get_value("Customer Shipping Account", second.name, "is_default"), 1)

	def test_the_country_makes_the_code_for_easypost(self):
		self.assertEqual(self.account.get_country_code(), "US")
		self.account.country = "Canada"
		self.assertEqual(self.account.get_country_code(), "CA")


class TestRatesAndBooking(CustomerAccountCase):
	def rated(self, reference: str | None = None, with_payment: bool = True) -> dict:
		"""An unbought Order with two parcels, as EasyPost answers a rate request."""
		options = {"options": {"payment": PAYMENT}} if with_payment else {}
		return {
			"id": "order_test_1",
			"reference": reference or self.shipment.name,
			"rates": RATES,
			"messages": [],
			"shipments": [dict(options), dict(options)],
		}

	def test_rates_bill_the_customer_through_your_own_account_only(self):
		with patch_easypost(mock_response(200, self.rated())) as request:
			rates = shipping.fetch_shipping_rates(self.shipment.name)

		order = request.call_args.kwargs["json"]["order"]
		self.assertEqual(order["carrier_accounts"], ["ca_fedex_own"])
		self.assertEqual([s["options"]["payment"] for s in order["shipments"]], [PAYMENT, PAYMENT])
		self.assertEqual([s["options"]["label_format"] for s in order["shipments"]], ["PNG", "PNG"])
		self.assertEqual([rate["carrier"] for rate in rates], ["FedEx"])

	def test_one_parcel_has_the_payment_in_its_shipment_options(self):
		shipment = make_shipment(parcels=[{"length": 30, "width": 20, "height": 10, "weight": 1, "count": 1}])
		shipment.db_set(
			{
				"delivery_customer": self.customer,
				"bill_shipping_to": CUSTOMER_ACCOUNT,
				"customer_shipping_account": self.account.name,
			}
		)
		rated = {"id": "shp_test_1", "reference": shipment.name, "rates": RATES, "messages": []}

		with patch_easypost(mock_response(200, rated)) as request:
			shipping.fetch_shipping_rates(shipment.name)

		options = request.call_args.kwargs["json"]["shipment"]["options"]
		self.assertEqual(options["payment"], PAYMENT)
		self.assertEqual(options["label_format"], "PNG")

	def test_rates_for_the_company_have_no_payment_option(self):
		self.shipment.db_set("bill_shipping_to", COMPANY_ACCOUNT)

		with patch_easypost(mock_response(200, self.rated(with_payment=False))) as request:
			shipping.fetch_shipping_rates(self.shipment.name)

		order = request.call_args.kwargs["json"]["order"]
		self.assertNotIn("options", order["shipments"][0])
		self.assertNotIn("payment", order["options"])

	def test_a_blocked_shipment_gets_no_rates_and_no_call(self):
		self.configure(bill=0)

		with patch_easypost(mock_response(200)) as request:
			self.assertRaisesRegex(
				frappe.ValidationError,
				"billed to your company",
				shipping.fetch_shipping_rates,
				self.shipment.name,
			)

		request.assert_not_called()

	def test_no_rates_for_the_account_says_what_to_check(self):
		rated = {**self.rated(), "rates": [RATES[1]]}

		with patch_easypost(mock_response(200, rated)):
			self.assertRaisesRegex(
				frappe.ValidationError,
				"account number and postal code",
				shipping.fetch_shipping_rates,
				self.shipment.name,
			)

	def test_the_label_is_billed_to_the_customer_account(self):
		bought = get_bought(self.shipment.name)

		make_rates_current(self.shipment)
		with patch_easypost(mock_response(200, self.rated()), mock_response(200, bought)) as request:
			shipping.create_shipment(self.shipment.name, "order_test_1", "FedEx", "FEDEX_GROUND")

		self.assertEqual(
			request.call_args_list[1].args[:2],
			("POST", "https://api.easypost.com/v2/orders/order_test_1/buy"),
		)
		self.shipment.reload()
		self.assertEqual(self.shipment.status, "Booked")
		self.assertEqual(self.shipment.label_billed_to, "Customer account: FedEx ending 6789")

	def test_rates_made_for_another_payer_are_not_bought(self):
		make_rates_current(self.shipment)
		with patch_easypost(mock_response(200, self.rated(with_payment=False))) as request:
			self.assertRaisesRegex(
				frappe.ValidationError,
				"different payer",
				shipping.create_shipment,
				self.shipment.name,
				"order_test_1",
				"FedEx",
				"FEDEX_GROUND",
			)

		self.assertEqual(request.call_count, 1)  # the check of the order, and no purchase

	def test_a_masked_account_number_in_the_order_is_accepted(self):
		masked = {**PAYMENT, "account": "*****6789"}
		rated = {**self.rated(), "shipments": [{"options": {"payment": masked}}] * 2}
		bought = get_bought(self.shipment.name)

		make_rates_current(self.shipment)
		with patch_easypost(mock_response(200, rated), mock_response(200, bought)):
			shipping.create_shipment(self.shipment.name, "order_test_1", "FedEx", "FEDEX_GROUND")

		self.assertEqual(frappe.db.get_value("Shipment", self.shipment.name, "status"), "Booked")

	def test_a_blocked_shipment_cannot_buy(self):
		self.configure(bill=0)

		with patch_easypost(mock_response(200)) as request:
			self.assertRaises(
				frappe.ValidationError,
				shipping.create_shipment,
				self.shipment.name,
				"order_test_1",
				"FedEx",
				"FEDEX_GROUND",
				1,
			)

		request.assert_not_called()

	def test_a_company_label_for_a_customer_who_pays_needs_a_confirmation(self):
		self.configure(bill=0, fallback="Warn")
		bought = get_bought(self.shipment.name)

		with patch_easypost(mock_response(200)) as request:
			self.assertRaises(
				frappe.ValidationError,
				shipping.create_shipment,
				self.shipment.name,
				"order_test_1",
				"FedEx",
				"FEDEX_GROUND",
			)
		request.assert_not_called()

		make_rates_current(self.shipment)
		with patch_easypost(mock_response(200, self.rated(with_payment=False)), mock_response(200, bought)):
			shipping.create_shipment(self.shipment.name, "order_test_1", "FedEx", "FEDEX_GROUND", 1)

		self.shipment.reload()
		self.assertEqual(self.shipment.label_billed_to, "Company account, confirmed by Administrator")
		comment = frappe.get_last_doc(
			"Comment", {"reference_name": self.shipment.name, "comment_type": "Comment"}
		)
		self.assertIn("bought this label on the company account", comment.content)

	def test_a_company_label_says_so(self):
		self.shipment.db_set("bill_shipping_to", COMPANY_ACCOUNT)
		bought = get_bought(self.shipment.name)

		make_rates_current(self.shipment)
		with patch_easypost(mock_response(200, self.rated(with_payment=False)), mock_response(200, bought)):
			shipping.create_shipment(self.shipment.name, "order_test_1", "FedEx", "FEDEX_GROUND")

		self.assertEqual(
			frappe.db.get_value("Shipment", self.shipment.name, "label_billed_to"), "Company account"
		)


class TestAccountNumberIsHidden(UnitTestCase):
	def test_the_number_is_hidden_in_a_request(self):
		body = {"shipment": {"options": {"label_format": "PNG", "payment": PAYMENT}}}

		self.assertEqual(redact_accounts(body)["shipment"]["options"]["payment"]["account"], "****6789")

	def test_the_number_is_hidden_in_every_shipment_of_an_order(self):
		body = {
			"order": {"shipments": [{"options": {"payment": PAYMENT}}, {"options": {"payment": PAYMENT}}]}
		}

		accounts = [s["options"]["payment"]["account"] for s in redact_accounts(body)["order"]["shipments"]]

		self.assertEqual(accounts, ["****6789", "****6789"])

	def test_the_original_body_is_not_changed(self):
		body = {"options": {"payment": PAYMENT}}
		redact_accounts(body)

		self.assertEqual(body["options"]["payment"]["account"], NUMBER)

	def test_other_bodies_stay_as_they_are(self):
		for body in (
			None,
			"plain text",
			[1, 2],
			{"payment": "SENDER"},
			{"options": {"payment": {"type": "SENDER"}}},
		):
			self.assertEqual(redact_accounts(body), body)


class TestPaymentMatches(UnitTestCase):
	def test_the_sender_pays_when_there_is_no_option_or_a_sender_option(self):
		for shipment in ({}, {"options": {}}, {"options": {"payment": {"type": "SENDER"}}}):
			self.assertTrue(payment_matches({"shipments": [shipment]}, None))

	def test_a_customer_option_does_not_match_a_sender_plan(self):
		self.assertFalse(payment_matches({"shipments": [{"options": {"payment": PAYMENT}}]}, None))

	def test_every_parcel_must_have_the_customer_option(self):
		order = {"shipments": [{"options": {"payment": PAYMENT}}, {}]}

		self.assertFalse(payment_matches(order, PAYMENT))

	def test_another_account_does_not_match(self):
		other = {**PAYMENT, "account": "999999999"}

		self.assertFalse(payment_matches({"shipments": [{"options": {"payment": other}}]}, PAYMENT))

	def test_a_masked_account_matches(self):
		masked = {**PAYMENT, "account": "*****6789"}

		self.assertTrue(payment_matches({"shipments": [{"options": {"payment": masked}}]}, PAYMENT))


def make_account(customer: str, carrier: str = "FedEx", number: str = NUMBER, **values):
	return frappe.get_doc(
		doctype="Customer Shipping Account",
		customer=customer,
		carrier=carrier,
		account_number=number,
		postal_code="80234",
		**values,
	).insert()


def get_bought(reference: str) -> dict:
	"""A bought Order with two parcels."""
	from easypost_shipping.tests.test_shipping import get_order

	return get_order(reference)
