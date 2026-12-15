# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import re

import frappe
from erpnext.stock.doctype.shipment.shipment import get_company_contact
from frappe import _
from frappe.utils import escape_html
from frappe.utils.data import cint

from easypost_shipping.easypost_shipping import payloads
from easypost_shipping.easypost_shipping.cancellations import warn_about_old_label
from easypost_shipping.easypost_shipping.customer_accounts import (
	MODE_BLOCKED,
	MODE_CONFIRM,
	MODE_CUSTOMER,
	check_can_buy,
	get_billing_plan,
)
from easypost_shipping.easypost_shipping.customs import get_customs
from easypost_shipping.easypost_shipping.doctype.parcel_service_type.parcel_service_type import (
	get_enabled_services,
)
from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.easypost_shipping.payloads import EASYPOST_PROVIDER
from easypost_shipping.easypost_shipping.service_catalog import add_quoted_services
from easypost_shipping.easypost_shipping.tracking_statuses import FINAL_STATUSES
from easypost_shipping.easypost_shipping.utils import (
	get_address,
	get_contact,
	get_country_code,
	get_pickup_phone,
	mark_preferred,
	show_error_alert,
)

EASYPOST_ID = re.compile(r"(shp|order)_[A-Za-z0-9_]+")


@frappe.whitelist()
def fetch_shipping_rates(shipment: str, locked: int = 0) -> list[dict]:
	"""Rates for a submitted Shipment, cheapest first.

	locked=1 rates only the Shipment's Shipping Service (the method fixed on the Sales Order).
	locked=0 rates every enabled carrier account and service (the override).
	"""
	shipment_doc = get_submitted_shipment(shipment)
	settings = frappe.get_cached_doc("EasyPost Settings")
	plan = get_billing_plan(shipment_doc)
	if plan.mode == MODE_BLOCKED:
		frappe.throw(escape_html(plan.message), title=_("Customer Pays for Shipping"))

	carrier = None
	if cint(locked):
		if not shipment_doc.shipping_service:
			frappe.throw(_("Set a Shipping Service on Shipment {0}.").format(shipment_doc.name))
		carrier = frappe.db.get_value("Parcel Service Type", shipment_doc.shipping_service, "parcel_service")

	locked_service = shipment_doc.shipping_service if carrier else None
	if plan.mode == MODE_CUSTOMER:
		# Only your own accounts of the customer's carrier can bill the customer.
		carrier = plan.account.carrier
		account_ids = settings.get_own_account_ids(carrier)
	else:
		account_ids = settings.get_account_ids(carrier)
	services = get_services(locked_service)

	warn_about_old_label(shipment_doc)
	from_address, to_address, parcels = get_rate_request(shipment_doc, settings)
	customs = get_customs(shipment_doc, from_address, to_address)
	references = get_label_references(shipment_doc)
	easypost_object = get_easypost_client(shipment_doc.name).rate(
		reference=shipment_doc.name,
		from_address=from_address,
		to_address=to_address,
		parcels=parcels,
		account_ids=account_ids,
		payment=plan.payment,
		customs=customs,
		references=references,
	)
	if not easypost_object:
		return []

	# The rates are for these details. A later change makes Buy Label refuse them.
	fingerprint = payloads.get_rate_fingerprint(
		from_address, to_address, parcels, plan.payment, customs, references
	)
	shipment_doc.db_set("rates_fingerprint", fingerprint, update_modified=False)

	# A quoted service that is missing is added first, so that the filter cannot hide its rate.
	if add_quoted_services(easypost_object.get("rates") or []) and not locked_service:
		services = get_services(None)
	rates = payloads.filter_rates(easypost_object.get("rates") or [], set(account_ids), services)
	if not rates and plan.mode == MODE_CUSTOMER:
		frappe.throw(
			_(
				"EasyPost returned no {0} rates for the customer's account. Check the account number and postal code."
			).format(escape_html(carrier)),
			title=_("No Rates"),
		)
	if carrier and not rates:
		frappe.throw(
			_("EasyPost did not offer {0} for this shipment.").format(
				frappe.bold(shipment_doc.shipping_service)
			)
		)

	prices = [payloads.get_service_dict(rate, easypost_object["id"]) for rate in rates]
	locked_codes = get_locked_codes(shipment_doc)
	for price in prices:
		price.is_locked = int((price.carrier.lower(), price.service_name) in locked_codes)
	return sorted(mark_preferred(prices), key=lambda k: k["total_price"])


@frappe.whitelist()
def create_shipment(
	shipment: str, order_id: str, carrier: str, service_name: str, confirm_company_billing: int = 0
) -> dict:
	"""Buy the selected rate and store the booking on the Shipment and its Delivery Notes.

	order_id is the EasyPost Shipment (shp_) or Order (order_) id returned with the rate.
	confirm_company_billing allows a label on your account for a customer who pays, in Warn mode.
	"""
	# The id comes from the browser and becomes part of the EasyPost URL.
	if not EASYPOST_ID.fullmatch(order_id):
		frappe.throw(
			_("{0} is not an EasyPost shipment or order id.").format(frappe.bold(escape_html(order_id)))
		)

	# The row lock makes a second click wait, then fail on the shipment_id check.
	shipment_doc = get_submitted_shipment(shipment, for_update=True)
	if shipment_doc.shipment_id:
		frappe.throw(_("Shipment {0} is already booked.").format(shipment_doc.name))

	plan = get_billing_plan(shipment_doc)
	check_can_buy(plan, carrier, bool(cint(confirm_company_billing)))
	check_rates_are_current(shipment_doc, plan)

	shipment_info = get_easypost_client(shipment_doc.name).buy(
		shipment_doc.name, order_id, carrier, service_name, payment=plan.payment
	)
	shipment_doc.db_set(
		{**shipment_info, "status": "Booked", "label_billed_to": plan.billed_to(frappe.session.user)}
	)
	if plan.mode == MODE_CONFIRM:
		shipment_doc.add_comment(
			"Comment",
			_("{0} bought this label on the company account. {1}").format(
				escape_html(frappe.session.user), escape_html(plan.message)
			),
		)

	# EasyPost has charged for the label now, so a failure here must not roll back the booking.
	try:
		update_delivery_note(get_delivery_notes(shipment_doc), shipment_info=shipment_info)
		# db_set fires no document event, so other apps hook on_booked to see the booking.
		shipment_doc.run_method("on_booked")
	except Exception:
		show_error_alert("updating the Delivery Notes")

	return shipment_info


def get_rate_request(shipment_doc, settings) -> tuple[dict, dict, list[dict]]:
	"""What EasyPost needs for rates: the two addresses, and the parcels in ounces and inches."""
	from_address, to_address = get_from_address(shipment_doc), get_to_address(shipment_doc)
	check_no_customs_needed(from_address, to_address)
	return (
		from_address,
		to_address,
		payloads.get_parcel_list(
			[p.as_dict() for p in shipment_doc.shipment_parcel], *settings.get_unit_factors()
		),
	)


def check_no_customs_needed(from_address: dict, to_address: dict):
	"""Stop before EasyPost does. It refuses these routes without customs details, and the app sends none."""
	if not payloads.get_customs_reason(from_address, to_address):
		return

	frappe.throw(
		_(
			"The delivery address is in another country ({0}). The carrier needs customs details for it, and this app does not send them yet."
		).format(frappe.bold(escape_html(to_address.get("country") or "")))
		+ "<br><br>"
		+ _(
			"Book the label on the carrier site. Then click Tools > Add Label Made Elsewhere on this Shipment."
		),
		title=_("Customs Details Needed"),
	)


def check_rates_are_current(shipment_doc, plan):
	"""Refuse rates that were made before a detail of the label changed, such as an Address or a Contact."""
	settings = frappe.get_cached_doc("EasyPost Settings")
	request = get_rate_request(shipment_doc, settings)
	customs = get_customs(shipment_doc, request[0], request[1])
	fingerprint = payloads.get_rate_fingerprint(
		*request, plan.payment, customs, get_label_references(shipment_doc)
	)
	if not shipment_doc.rates_fingerprint or fingerprint != shipment_doc.rates_fingerprint:
		frappe.throw(
			_("The details of this Shipment changed after the rates were made. Compare the rates again."),
			title=_("Rates Not Current"),
		)


@frappe.whitelist()
def print_shipping_label(shipment: str) -> list[str]:
	shipment_doc = get_booked_shipment(shipment, "read")
	return get_easypost_client(shipment_doc.name).get_label(shipment_doc.shipment_id)


@frappe.whitelist()
def update_tracking(shipment: str) -> dict | None:
	return track_shipment(get_booked_shipment(shipment, "write"))


def update_tracking_info_daily():
	"""Update tracking for EasyPost Shipments that are not delivered, and their Delivery Notes."""
	if not frappe.db.get_single_value("EasyPost Settings", "enabled"):
		return

	shipments = frappe.get_all(
		"Shipment",
		filters={
			"docstatus": 1,
			"status": "Booked",
			"service_provider": EASYPOST_PROVIDER,
			"shipment_id": ["!=", ""],
			"tracking_status": ["not in", list(FINAL_STATUSES)],
		},
		pluck="name",
	)
	for shipment in shipments:
		# Commit each Shipment, so one failure does not undo or stop the others.
		try:
			track_shipment(frappe.get_doc("Shipment", shipment))
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"EasyPost tracking failed for Shipment {shipment}")


def track_shipment(shipment_doc) -> dict | None:
	tracking_data = get_easypost_client(shipment_doc.name).get_tracking_data(shipment_doc.shipment_id)
	if not tracking_data:
		return None

	return save_tracking(shipment_doc, tracking_data)


def save_tracking(shipment_doc, tracking_data: dict) -> dict:
	# Completed is a core Shipment status that nothing in ERPNext sets. Delivery of every parcel ends it.
	status = "Completed" if tracking_data["tracking_status"] == "Delivered" else shipment_doc.status
	shipment_doc.db_set({**tracking_data, "status": status})
	update_delivery_note(get_delivery_notes(shipment_doc), tracking_info=tracking_data)

	return tracking_data


def get_services(shipping_service: str | None) -> set[tuple[str, str]]:
	if not shipping_service:
		return get_enabled_services()
	doc = frappe.get_cached_doc("Parcel Service Type", shipping_service)
	return {(doc.parcel_service.lower(), code) for code in doc.get_service_codes()}


def get_locked_codes(shipment_doc) -> set[tuple[str, str]]:
	"""(carrier in lower case, service code) of the Shipping Service on the Shipment, with its aliases."""
	if not shipment_doc.shipping_service or not frappe.db.exists(
		"Parcel Service Type", shipment_doc.shipping_service
	):
		return set()
	return get_services(shipment_doc.shipping_service)


def get_submitted_shipment(shipment: str, for_update: bool = False):
	shipment_doc = frappe.get_doc("Shipment", shipment, for_update=for_update)
	shipment_doc.check_permission("write")
	if shipment_doc.docstatus != 1:
		frappe.throw(_("Please submit Shipment {0} first.").format(shipment_doc.name))
	if shipment_doc.pallets == "Yes":
		frappe.throw(_("Pallet shipments go LTL and cannot be booked with EasyPost."))
	return shipment_doc


def get_booked_shipment(shipment: str, permission_type: str):
	shipment_doc = frappe.get_doc("Shipment", shipment)
	shipment_doc.check_permission(permission_type)
	if shipment_doc.service_provider != EASYPOST_PROVIDER or not shipment_doc.shipment_id:
		frappe.throw(_("Shipment {0} was not booked with EasyPost.").format(shipment_doc.name))
	return shipment_doc


def get_from_address(shipment_doc) -> dict:
	address = get_address(shipment_doc.pickup_address_name)
	address.phone = get_pickup_phone(shipment_doc)
	return payloads.get_easypost_address(
		address, get_pickup_contact(shipment_doc), get_pickup_company_name(shipment_doc)
	)


def get_to_address(shipment_doc) -> dict:
	address = get_address(shipment_doc.delivery_address_name)
	contact = get_contact(shipment_doc.delivery_contact_name)
	# The Phone of the Shipment comes first, then the Contact, then the Address.
	address.phone = shipment_doc.get("delivery_contact_phone") or contact.phone or address.phone

	return payloads.apply_ship_to(
		payloads.get_easypost_address(address, contact, get_delivery_company_name(shipment_doc)),
		get_label_values(shipment_doc),
	)


def get_label_values(shipment_doc) -> dict:
	"""The Shipping Label of the Shipment as EasyPost names it. Empty for a Shipment from before the section."""
	if not shipment_doc.get("ship_to_filled") and not shipment_doc.get("ship_to_address_line1"):
		return {}

	country = shipment_doc.get("ship_to_country")
	return {
		"name": (shipment_doc.get("ship_to_name") or "").strip(),
		"attention": (shipment_doc.get("ship_to_attention") or "").strip(),
		"street1": (shipment_doc.get("ship_to_address_line1") or "").strip(),
		"street2": (shipment_doc.get("ship_to_address_line2") or "").strip(),
		"city": (shipment_doc.get("ship_to_city") or "").strip(),
		"state": (shipment_doc.get("ship_to_state") or "").strip(),
		"zip": (shipment_doc.get("ship_to_pincode") or "").replace(" ", ""),
		"country": get_country_code(country) if country else "",
		"email": (shipment_doc.get("ship_to_email") or "").strip(),
	}


def get_label_references(shipment_doc) -> dict:
	return payloads.get_label_references(
		shipment_doc.get("label_po"),
		shipment_doc.get("label_reference"),
		shipment_doc.get("label_department"),
		shipment_doc.get("label_invoice"),
	)


def get_pickup_contact(shipment_doc):
	if shipment_doc.pickup_from_type != "Company":
		return get_contact(shipment_doc.pickup_contact_name)

	pickup_contact = get_company_contact(user=shipment_doc.pickup_contact_person)
	pickup_contact.email_id = pickup_contact.pop("email", None)
	return pickup_contact


def get_pickup_company_name(shipment_doc) -> str | None:
	if shipment_doc.pickup_from_type == "Company":
		return frappe.db.get_value("Company", shipment_doc.pickup_company, "company_name")
	return None


def get_delivery_company_name(shipment_doc) -> str | None:
	if shipment_doc.delivery_customer:
		return frappe.db.get_value("Customer", shipment_doc.delivery_customer, "customer_name")
	if shipment_doc.delivery_supplier:
		return frappe.db.get_value("Supplier", shipment_doc.delivery_supplier, "supplier_name")
	if shipment_doc.delivery_company:
		return frappe.db.get_value("Company", shipment_doc.delivery_company, "company_name")

	return None


def get_delivery_notes(shipment_doc) -> list[str]:
	return list({row.delivery_note for row in shipment_doc.shipment_delivery_note if row.delivery_note})


def update_delivery_note(delivery_notes, shipment_info=None, tracking_info=None):
	# set_value, because the Delivery Notes are already submitted
	for delivery_note in delivery_notes:
		if shipment_info:
			frappe.db.set_value(
				"Delivery Note",
				delivery_note,
				{
					"delivery_type": "Parcel Service",
					"parcel_service": shipment_info.get("carrier"),
					"parcel_service_type": shipment_info.get("carrier_service"),
				},
			)
		if tracking_info:
			frappe.db.set_value(
				"Delivery Note",
				delivery_note,
				{
					"tracking_number": tracking_info.get("awb_number"),
					"tracking_url": tracking_info.get("tracking_url"),
					"tracking_status": tracking_info.get("tracking_status"),
					"tracking_status_info": tracking_info.get("tracking_status_info"),
				},
			)
