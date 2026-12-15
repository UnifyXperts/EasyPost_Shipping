from unittest.mock import DEFAULT, patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import today

from easypost_shipping.easypost_shipping import shipping
from easypost_shipping.easypost_shipping.tracking_statuses import FINAL_STATUSES
from easypost_shipping.tests.delivery_notes import make_customer
from easypost_shipping.tests.utils import make_rates_current, mock_response, patch_easypost

RATES_ORDER = {
	"id": "order_test_1",
	"rates": [
		{"id": "rate_ups", "carrier": "UPS", "service": "Ground", "rate": "12.50", "currency": "USD"},
		{"id": "rate_usps", "carrier": "USPS", "service": "Priority", "rate": "9.10", "currency": "USD"},
	],
	"messages": [{"carrier": "FedEx", "message": "No account", "type": "rate_error"}],
}


def get_order_shipment(index: int, status: str) -> dict:
	return {
		"tracking_code": f"TRK{index}",
		"selected_rate": {"carrier": "USPS", "service": "Priority", "rate": "4.55"},
		"postage_label": {"label_url": f"https://labels.test/{index}.pdf"},
		"tracker": {
			"tracking_code": f"TRK{index}",
			"status": status,
			"status_detail": f"{status}_detail",
			"public_url": f"https://track.test/{index}",
		},
	}


def get_order(reference: str, status: str = "pre_transit") -> dict:
	"""Return a bought Order with two parcels."""
	return {
		"id": "order_test_1",
		"reference": reference,
		"shipments": [get_order_shipment(1, status), get_order_shipment(2, status)],
	}


def get_unbought_order(reference: str) -> dict:
	return {"id": "order_test_1", "reference": reference, "shipments": [{}, {}]}


SERVICE_DATA = {"order_id": "order_test_1", "carrier": "USPS", "service_name": "Priority"}


class TestShipping(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		# Registered before the rollback that super() adds, so it runs after it. The cached settings
		# would otherwise keep the test key on the site after the rollback.
		cls.addClassCleanup(frappe.clear_document_cache, "EasyPost Settings", "EasyPost Settings")
		super().setUpClass()

	def setUp(self):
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
					"carrier_accounts": [],
				}
			)
			settings.save()

		self.shipment = make_shipment()

	def test_fetch_shipping_rates_sends_order_and_sorts_by_price(self):
		with patch_easypost(mock_response(200, RATES_ORDER)) as request:
			rates = shipping.fetch_shipping_rates(self.shipment.name)

		self.assertEqual([rate.service_name for rate in rates], ["Priority", "Ground"])
		self.assertEqual(rates[0].order_id, "order_test_1")
		self.assertEqual(rates[0].total_price, 9.10)

		method, url = request.call_args.args
		self.assertEqual((method, url), ("POST", "https://api.easypost.com/v2/orders"))
		order = request.call_args.kwargs["json"]["order"]
		self.assertEqual(order["reference"], self.shipment.name)
		self.assertEqual(order["options"], {"label_format": "PNG", "label_size": "4x6"})
		self.assertEqual(len(order["shipments"]), 2)
		self.assertEqual(
			order["shipments"][0]["parcel"], {"weight": 35.3, "length": 11.8, "width": 7.9, "height": 3.9}
		)
		self.assertEqual(order["from_address"]["name"], "Pickup Person")
		self.assertEqual(order["to_address"]["state"], "NY")
		self.assertEqual(order["to_address"]["country"], "US")

	def test_rates_require_submitted_shipment(self):
		draft = make_shipment(submit=False)
		self.assertRaises(frappe.ValidationError, shipping.fetch_shipping_rates, draft.name)

	def test_rate_errors_from_easypost_are_shown(self):
		error = mock_response(422, {"error": {"message": "Invalid zip"}})
		with patch_easypost(error), self.assertRaisesRegex(frappe.ValidationError, "Invalid zip"):
			shipping.fetch_shipping_rates(self.shipment.name)

	def test_create_shipment_books_the_selected_rate(self):
		make_rates_current(self.shipment)
		with (
			patch_easypost(
				mock_response(200, get_unbought_order(self.shipment.name)),
				mock_response(200, get_order(self.shipment.name)),
			) as request,
			patch.object(shipping, "update_delivery_note") as update_delivery_note,
		):
			shipping.create_shipment(self.shipment.name, **SERVICE_DATA)

		check_call, buy_call = request.call_args_list
		self.assertEqual(check_call.args, ("GET", "https://api.easypost.com/v2/orders/order_test_1"))
		self.assertEqual(buy_call.args, ("POST", "https://api.easypost.com/v2/orders/order_test_1/buy"))
		self.assertEqual(buy_call.kwargs["json"], {"carrier": "USPS", "service": "Priority"})

		self.shipment.reload()
		self.assertEqual(self.shipment.status, "Booked")
		self.assertEqual(self.shipment.service_provider, "EasyPost")
		self.assertEqual(self.shipment.shipment_id, "order_test_1")
		self.assertEqual(self.shipment.awb_number, "TRK1, TRK2")
		self.assertEqual(self.shipment.shipment_amount, 9.10)
		self.assertEqual(self.shipment.carrier, "USPS")
		self.assertEqual(self.shipment.carrier_service, "Priority")
		update_delivery_note.assert_called_once()

	def test_order_of_another_shipment_is_not_bought(self):
		make_rates_current(self.shipment)
		with (
			patch_easypost(mock_response(200, get_unbought_order("SHIP-OTHER"))) as request,
			self.assertRaisesRegex(frappe.ValidationError, "does not belong"),
		):
			shipping.create_shipment(self.shipment.name, **SERVICE_DATA)

		request.assert_called_once()

	def test_bought_order_is_recorded_without_buying_again(self):
		make_rates_current(self.shipment)
		with patch_easypost(mock_response(200, get_order(self.shipment.name))) as request:
			shipping.create_shipment(self.shipment.name, **SERVICE_DATA)

		request.assert_called_once()
		self.shipment.reload()
		self.assertEqual(self.shipment.shipment_id, "order_test_1")

	def test_delivery_note_failure_keeps_the_booking(self):
		make_rates_current(self.shipment)
		with (
			patch_easypost(mock_response(200, get_order(self.shipment.name))),
			patch.object(shipping, "update_delivery_note", side_effect=frappe.ValidationError),
		):
			shipping.create_shipment(self.shipment.name, **SERVICE_DATA)

		self.shipment.reload()
		self.assertEqual(self.shipment.status, "Booked")

	def test_shipment_cannot_be_booked_twice(self):
		self.book_shipment()
		self.assertRaisesRegex(
			frappe.ValidationError,
			"already booked",
			shipping.create_shipment,
			self.shipment.name,
			**SERVICE_DATA,
		)

	def test_print_shipping_label_returns_label_urls(self):
		self.book_shipment()
		with patch_easypost(mock_response(200, get_order(self.shipment.name))):
			labels = shipping.print_shipping_label(self.shipment.name)

		self.assertEqual(labels, ["https://labels.test/1.pdf", "https://labels.test/2.pdf"])

	def test_label_needs_an_easypost_booking(self):
		self.assertRaises(frappe.ValidationError, shipping.print_shipping_label, self.shipment.name)

	def test_update_tracking_stores_status(self):
		self.book_shipment()
		with patch_easypost(mock_response(200, get_order(self.shipment.name, "delivered"))):
			tracking = shipping.update_tracking(self.shipment.name)

		self.assertEqual(tracking["tracking_status"], "Delivered")
		self.shipment.reload()
		self.assertEqual(self.shipment.tracking_status, "Delivered")
		self.assertEqual(self.shipment.tracking_status_info, "delivered_detail (2)")
		self.assertEqual(self.shipment.tracking_url, "https://track.test/1, https://track.test/2")

	def test_daily_job_only_tracks_booked_easypost_shipments(self):
		self.book_shipment()
		other = make_shipment()
		other.db_set({"status": "Booked", "service_provider": "SendCloud", "shipment_id": "sc_1"})

		with patch_transaction(), patch.object(shipping, "track_shipment") as track_shipment:
			shipping.update_tracking_info_daily()

		tracked = [call.args[0].name for call in track_shipment.call_args_list]
		self.assertIn(self.shipment.name, tracked)
		self.assertNotIn(other.name, tracked)

	def test_daily_job_stops_tracking_after_a_final_status(self):
		self.book_shipment()
		self.shipment.db_set("tracking_status", "In Transit")
		finished = {}
		for status in FINAL_STATUSES:
			shipment = make_shipment()
			shipment.db_set(
				{
					"status": "Booked",
					"service_provider": "EasyPost",
					"shipment_id": f"order_{len(finished)}",
					"tracking_status": status,
				}
			)
			finished[status] = shipment.name

		with patch_transaction(), patch.object(shipping, "track_shipment") as track_shipment:
			shipping.update_tracking_info_daily()

		tracked = [call.args[0].name for call in track_shipment.call_args_list]
		self.assertIn(self.shipment.name, tracked)
		self.assertFalse(set(finished.values()) & set(tracked))

	def test_daily_job_continues_after_a_failure(self):
		self.book_shipment()
		failing = make_shipment()
		failing.db_set({"status": "Booked", "service_provider": "EasyPost", "shipment_id": "order_fail"})

		def track(shipment_doc):
			if shipment_doc.name == failing.name:
				raise frappe.ValidationError

		with (
			patch_transaction(),
			patch.object(shipping, "track_shipment", side_effect=track) as track_shipment,
			patch("frappe.log_error") as log_error,
		):
			shipping.update_tracking_info_daily()

		tracked = [call.args[0].name for call in track_shipment.call_args_list]
		self.assertIn(self.shipment.name, tracked)
		self.assertIn(failing.name, tracked)
		log_error.assert_called_once()

	def test_delivery_notes_are_deduplicated(self):
		shipment = frappe._dict(
			shipment_delivery_note=[
				frappe._dict(delivery_note="DN-1"),
				frappe._dict(delivery_note="DN-1"),
				frappe._dict(delivery_note=None),
			]
		)
		self.assertEqual(shipping.get_delivery_notes(shipment), ["DN-1"])

	def test_single_parcel_uses_shipments_api_and_buys_by_rate_id(self):
		single = make_shipment(parcels=[{"length": 30, "width": 20, "height": 10, "weight": 1, "count": 1}])
		with patch_easypost(mock_response(200, get_rated_shipment(single.name))) as request:
			rates = shipping.fetch_shipping_rates(single.name)

		self.assertEqual(request.call_args.args, ("POST", "https://api.easypost.com/v2/shipments"))
		self.assertEqual(request.call_args.kwargs["json"]["shipment"]["parcel"]["weight"], 35.3)
		self.assertEqual(rates[0].order_id, "shp_test_1")

		bought = {**get_rated_shipment(single.name), **get_order_shipment(1, "pre_transit")}
		make_rates_current(single)
		with (
			patch_easypost(
				mock_response(200, get_rated_shipment(single.name)), mock_response(200, bought)
			) as request,
			patch.object(shipping, "update_delivery_note"),
		):
			shipping.create_shipment(single.name, "shp_test_1", "USPS", "Priority")

		get_call, buy_call = request.call_args_list
		self.assertEqual(get_call.args, ("GET", "https://api.easypost.com/v2/shipments/shp_test_1"))
		self.assertEqual(buy_call.args, ("POST", "https://api.easypost.com/v2/shipments/shp_test_1/buy"))
		self.assertEqual(buy_call.kwargs["json"], {"rate": {"id": "rate_usps"}})
		single.reload()
		self.assertEqual(single.shipment_id, "shp_test_1")

	def test_only_enabled_carrier_accounts_are_rated(self):
		set_carrier_accounts([("USPS", "ca_usps", 1), ("UPS", "ca_ups", 0)])
		rates_order = {**RATES_ORDER, "rates": with_accounts(RATES_ORDER["rates"])}
		with patch_easypost(mock_response(200, rates_order)) as request:
			rates = shipping.fetch_shipping_rates(self.shipment.name)

		self.assertEqual(request.call_args.kwargs["json"]["order"]["carrier_accounts"], ["ca_usps"])
		self.assertEqual([rate.carrier for rate in rates], ["USPS"])

	def test_locked_service_rates_only_that_service(self):
		make_service_type("UPS", "Ground")
		make_service_type("USPS", "Priority")
		self.shipment.db_set("shipping_service", "UPS - Ground")

		with patch_easypost(mock_response(200, RATES_ORDER)):
			rates = shipping.fetch_shipping_rates(self.shipment.name, locked=1)

		self.assertEqual([(r.carrier, r.service_name) for r in rates], [("UPS", "Ground")])

	def test_locked_service_also_rates_its_alias_and_marks_it_locked(self):
		make_service_type("FedEx", "FEDEX_GROUND")
		make_service_type("UPS", "Ground")
		ground = frappe.get_doc("Parcel Service Type", "FedEx - FEDEX_GROUND")
		ground.append("parcel_service_type_alias", {"parcel_type_alias": "GROUND_HOME_DELIVERY"})
		ground.save()
		self.shipment.db_set("shipping_service", "FedEx - FEDEX_GROUND")
		home = {
			"id": "rate_home",
			"carrier": "FedEx",
			"service": "GROUND_HOME_DELIVERY",
			"rate": "11.00",
			"currency": "USD",
		}
		order = {**RATES_ORDER, "rates": [*RATES_ORDER["rates"], home]}

		with patch_easypost(mock_response(200, order)):
			locked = shipping.fetch_shipping_rates(self.shipment.name, locked=1)
		with patch_easypost(mock_response(200, order)):
			all_rates = shipping.fetch_shipping_rates(self.shipment.name)

		self.assertEqual(
			[(r.carrier, r.service_name, r.is_locked) for r in locked], [("FedEx", "GROUND_HOME_DELIVERY", 1)]
		)
		self.assertEqual(
			{(r.carrier, r.service_name): r.is_locked for r in all_rates},
			{("FedEx", "GROUND_HOME_DELIVERY"): 1, ("UPS", "Ground"): 0, ("USPS", "Priority"): 0},
		)

	def test_no_rate_is_locked_when_the_shipment_has_no_shipping_service(self):
		with patch_easypost(mock_response(200, RATES_ORDER)):
			rates = shipping.fetch_shipping_rates(self.shipment.name)

		self.assertEqual({r.is_locked for r in rates}, {0})

	def test_locked_service_that_is_not_offered_is_an_error(self):
		make_service_type("FedEx", "FEDEX_GROUND")
		self.shipment.db_set("shipping_service", "FedEx - FEDEX_GROUND")

		with (
			patch_easypost(mock_response(200, RATES_ORDER)),
			self.assertRaisesRegex(frappe.ValidationError, "did not offer"),
		):
			shipping.fetch_shipping_rates(self.shipment.name, locked=1)

	def test_label_size_comes_from_the_settings(self):
		frappe.db.set_single_value("EasyPost Settings", "label_size", "4x8")
		frappe.clear_document_cache("EasyPost Settings", "EasyPost Settings")
		shipment = make_shipment(parcels=[{"length": 30, "width": 20, "height": 10, "weight": 1, "count": 1}])

		with patch_easypost(mock_response(200, get_rated_shipment(shipment.name))) as request:
			shipping.fetch_shipping_rates(shipment.name)

		options = request.call_args.kwargs["json"]["shipment"]["options"]
		self.assertEqual(options["label_size"], "4x8")

	def test_pallets_are_not_booked_with_easypost(self):
		self.shipment.db_set("pallets", "Yes")
		self.assertRaisesRegex(
			frappe.ValidationError, "LTL", shipping.fetch_shipping_rates, self.shipment.name
		)

	def book_shipment(self):
		make_rates_current(self.shipment)
		with patch_easypost(mock_response(200, get_order(self.shipment.name))):
			shipping.create_shipment(self.shipment.name, **SERVICE_DATA)
		self.shipment.reload()


def get_rated_shipment(reference: str) -> dict:
	return {"id": "shp_test_1", "reference": reference, "rates": RATES_ORDER["rates"], "messages": []}


def with_accounts(rates: list[dict]) -> list[dict]:
	accounts = {"UPS": "ca_ups", "USPS": "ca_usps"}
	return [{**rate, "carrier_account_id": accounts[rate["carrier"]]} for rate in rates]


def set_carrier_accounts(rows: list[tuple[str, str, int]]):
	settings = frappe.get_single("EasyPost Settings")
	settings.set(
		"carrier_accounts",
		[
			{"carrier": carrier, "carrier_account_id": ca_id, "enabled": enabled}
			for carrier, ca_id, enabled in rows
		],
	)
	with patch_easypost(mock_response(200)):
		settings.save()


def make_service_type(carrier: str, service: str):
	if not frappe.db.exists("Parcel Service", carrier):
		frappe.get_doc(doctype="Parcel Service", parcel_service_name=carrier).insert()
	if not frappe.db.exists("Parcel Service Type", f"{carrier} - {service}"):
		frappe.get_doc(
			doctype="Parcel Service Type", parcel_service=carrier, parcel_service_type=service
		).insert()


def patch_transaction():
	"""Stop the daily job from committing or rolling back the test records."""
	return patch.multiple(frappe.db, commit=DEFAULT, rollback=DEFAULT)


def make_shipment(submit: bool = True, parcels: list[dict] | None = None):
	# ERPNext wants a party on both sides, with the address and the contact linked to it.
	customer = make_customer()
	shipment = frappe.get_doc(
		doctype="Shipment",
		pickup_from_type="Customer",
		pickup_customer=customer,
		pickup_address_name=make_address("_Test EP Pickup", "Austin", "TX", "78701", customer).name,
		pickup_contact_name=make_contact("Pickup", "Person", "+1 512 555 0100", customer).name,
		delivery_to_type="Customer",
		delivery_customer=customer,
		delivery_address_name=make_address("_Test EP Delivery", "New York", "NY", "10001", customer).name,
		delivery_contact_name=make_contact("Delivery", "Person", "+1 212 555 0100", customer).name,
		value_of_goods=100,
		pickup_date=today(),
		pickup_from="09:00",
		pickup_to="17:00",
		description_of_content="Test parcel",
		shipment_parcel=parcels or [{"length": 30, "width": 20, "height": 10, "weight": 1, "count": 2}],
	).insert()
	if submit:
		shipment.submit()
	return shipment


def make_address(
	title: str, city: str, state: str, pincode: str, customer: str | None = None, company: str | None = None
):
	return frappe.get_doc(
		doctype="Address",
		address_title=title,
		address_type="Shipping",
		address_line1="1 Test Street",
		city=city,
		state=state,
		pincode=pincode,
		country="United States",
		links=get_links(customer, company),
	).insert()


def make_contact(first_name: str, last_name: str, phone: str, customer: str | None = None):
	return frappe.get_doc(
		doctype="Contact",
		first_name=first_name,
		last_name=last_name,
		email_ids=[{"email_id": f"{first_name.lower()}@example.com", "is_primary": 1}],
		phone_nos=[{"phone": phone, "is_primary_phone": 1}],
		links=get_links(customer),
	).insert()


def get_links(customer: str | None, company: str | None = None) -> list[dict]:
	"""ERPNext checks that the address and the contact of a Shipment belong to its party."""
	links = [{"link_doctype": "Customer", "link_name": customer}] if customer else []
	if company:
		links.append({"link_doctype": "Company", "link_name": company})
	return links
