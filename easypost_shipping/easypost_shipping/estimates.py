# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""A shipping cost estimate on a Quotation or a Sales Order, and the shipping method chosen from it.

The user picks a box (Parcel Template) and a number of boxes. The goods are not packed yet, so the weight of
the order is split evenly over the boxes. The app asks EasyPost for rates only, as Compare Rates does, and no
label is bought. The user picks one rate. The app saves its cost on the document, and sets the Shipping
Service, which the Sales Order, the Delivery Note and the Shipment then use. With shipping charges on, the charge
goes into the Sales Taxes and Charges of a draft (shipping_charges.py).

The rates are kept in the cache for a short time, so that the cost that is saved is the cost that EasyPost
quoted and not a value from the browser.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.utils import cint, escape_html, flt, now_datetime

from easypost_shipping.easypost_shipping import customs, payloads
from easypost_shipping.easypost_shipping.customer_accounts import (
	MODE_BLOCKED,
	MODE_CUSTOMER,
	get_billing_plan,
)
from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.easypost_shipping.parcels import Box, WeightConverter
from easypost_shipping.easypost_shipping.service_catalog import add_quoted_services
from easypost_shipping.easypost_shipping.ship_to import FILLED_FIELDS, REFERENCE_FIELDS
from easypost_shipping.easypost_shipping.shipping import get_rate_request, get_services
from easypost_shipping.easypost_shipping.shipping_charges import get_charge, get_settings
from easypost_shipping.easypost_shipping.utils import mark_preferred

DOCTYPES = ("Quotation", "Sales Order")
CACHE_SECONDS = 1800
MAX_BOXES = 50


@frappe.whitelist()
def get_estimate_rates(doctype: str, name: str, parcel_template: str, boxes: int = 1) -> list[dict]:
	"""Rates for a Quotation or a Sales Order, cheapest first. Nothing is saved until the user picks one."""
	doc = get_order(doctype, name)
	boxes = cint(boxes)
	if not 1 <= boxes <= MAX_BOXES:
		frappe.throw(_("Boxes must be a number from 1 to {0}.").format(MAX_BOXES))

	settings = frappe.get_cached_doc("EasyPost Settings")
	plan = get_billing_plan(doc)
	if plan.mode == MODE_BLOCKED:
		frappe.throw(escape_html(plan.message), title=_("Customer Pays for Shipping"))

	parcels = get_order_parcels(doc, parcel_template, boxes, settings)
	from_address, to_address, easypost_parcels = get_rate_request(
		get_virtual_shipment(doc, parcels), settings
	)
	if payloads.is_military_address(to_address):
		customs.check_military_enabled()
	order_customs = customs.get_order_customs(doc, from_address, to_address)

	carrier = plan.account.carrier if plan.mode == MODE_CUSTOMER else None
	account_ids = settings.get_own_account_ids(carrier) if carrier else settings.get_account_ids(None)
	easypost_object = get_easypost_client().rate(
		reference=doc.name,
		from_address=from_address,
		to_address=to_address,
		parcels=easypost_parcels,
		account_ids=account_ids,
		payment=plan.payment,
		customs=order_customs,
	)
	if not easypost_object:
		return []

	# A quoted service that is missing is added first, so that the filter cannot hide its rate.
	add_quoted_services(easypost_object.get("rates") or [])
	rates = payloads.filter_rates(easypost_object.get("rates") or [], set(account_ids), get_services(None))
	if not rates:
		frappe.throw(_("EasyPost returned no rates for this order."), title=_("No Rates"))

	prices = mark_preferred([payloads.get_service_dict(rate, easypost_object["id"]) for rate in rates])
	prices.sort(key=lambda price: price["total_price"])
	add_shipping_charges(prices, doc)

	frappe.cache.set_value(
		get_cache_key(doc),
		{
			"rates": prices,
			"parcel_template": parcel_template,
			"boxes": boxes,
			"weight": parcels[0]["weight"],
			"weight_uom": settings.parcel_weight_uom or "Pound",
		},
		expires_in_sec=CACHE_SECONDS,
	)
	return prices


@frappe.whitelist(methods=["POST"])
def save_estimate(doctype: str, name: str, carrier: str, service_name: str) -> dict:
	"""Save the chosen rate on the document: its cost, and its service as the Shipping Service."""
	doc = get_order(doctype, name)
	quote = frappe.cache.get_value(get_cache_key(doc))
	rate = quote and next(
		(r for r in quote["rates"] if r["carrier"] == carrier and r["service_name"] == service_name), None
	)
	if not rate:
		frappe.throw(_("The rates are too old. Click Estimate Shipping again."), title=_("Rates Expired"))

	service_type = find_service_type(carrier, service_name)
	values = {
		"estimated_shipping_cost": rate["total_price"],
		"estimated_shipping_info": get_info(quote, rate),
		"estimate_fingerprint": get_order_fingerprint(doc),
	}
	if service_type:
		values["shipping_service"] = service_type

	frappe.db.set_value(doc.doctype, doc.name, values, update_modified=False)
	doc.add_comment(
		"Comment",
		_("Shipping estimate: {0}").format(escape_html(values["estimated_shipping_info"])),
	)
	frappe.cache.delete_value(get_cache_key(doc))
	return {"shipping_service": service_type, "cost": rate["total_price"], "currency": rate["currency"]}


@frappe.whitelist()
def get_estimate_status(doctype: str, name: str) -> str | None:
	"""None without an estimate, else current or outdated. The estimate is outdated when the order changed."""
	doc = get_order(doctype, name, ptype="read")
	if not doc.estimated_shipping_cost:
		return None

	return "current" if doc.estimate_fingerprint == get_order_fingerprint(doc) else "outdated"


def add_shipping_charges(prices: list[dict], doc):
	"""The charge for each rate, when shipping charges are on and the document is a draft.

	The form asks the user to confirm it, and puts it on the document. A submitted one cannot change its charges.
	"""
	settings = get_settings()
	if not settings or doc.docstatus != 0:
		return

	for price in prices:
		price["shipping_charge"] = get_charge(price["total_price"], settings)
		price["shipping_markup"] = flt(settings.shipping_markup_percent)
		price["shipping_charge_account"] = settings.shipping_charge_account


def get_order(doctype: str, name: str, ptype: str = "write"):
	if doctype not in DOCTYPES:
		frappe.throw(_("Estimate Shipping does not work on {0}.").format(escape_html(doctype)))

	frappe.has_permission(doctype, ptype, name, throw=True)
	doc = frappe.get_doc(doctype, name)
	if doc.docstatus == 2:
		frappe.throw(_("{0} {1} is cancelled.").format(_(doctype), frappe.bold(name)))
	return doc


def get_cache_key(doc) -> str:
	return f"easypost_estimate::{frappe.session.user}::{doc.doctype}::{doc.name}"


def get_customer(doc) -> str | None:
	"""The customer of the document. A Quotation can be for a Lead, which has none."""
	if doc.doctype == "Quotation":
		return doc.party_name if doc.quotation_to == "Customer" else None
	return doc.customer


def get_order_parcels(doc, parcel_template: str, boxes: int, settings) -> list[dict]:
	"""The weight of the goods split evenly over the boxes, each with the empty weight of its box."""
	box = Box.from_template(parcel_template)
	stock_items = set(
		frappe.get_all(
			"Item",
			filters={"name": ["in", [row.item_code for row in doc.items]], "is_stock_item": 1},
			pluck="name",
		)
	)
	rows = [row for row in doc.items if row.item_code in stock_items]
	missing = sorted({row.item_code for row in rows if not flt(row.total_weight)})
	if missing:
		frappe.throw(
			_("The estimate needs the weight of each item. Set Weight Per Unit on the Item {0}.").format(
				frappe.bold(escape_html(", ".join(missing)))
			),
			title=_("Weight Needed"),
		)
	if not rows:
		frappe.throw(
			_("The {0} has no stock items to ship.").format(_(doc.doctype)), title=_("Nothing to Ship")
		)

	converter = WeightConverter(settings.parcel_weight_uom or "Pound")
	goods = sum(converter.convert(row.total_weight, row.weight_uom) for row in rows)
	return [box.parcel(goods / boxes + box.tare) for _box in range(boxes)]


def get_virtual_shipment(doc, parcels: list[dict]):
	"""A Shipment that is never saved. It lets the estimate use the code that Compare Rates uses."""
	if not doc.shipping_address_name:
		frappe.throw(
			_("Set the Shipping Address on the {0}.").format(_(doc.doctype)), title=_("Address Needed")
		)

	pickup_address = get_default_address("Company", doc.company)
	if not pickup_address:
		frappe.throw(
			_("Company {0} has no address. Add one to send from.").format(
				frappe.bold(escape_html(doc.company))
			),
			title=_("Address Needed"),
		)

	shipment = frappe.new_doc("Shipment")
	shipment.update(
		{
			"pickup_from_type": "Company",
			"pickup_company": doc.company,
			"pickup_address_name": pickup_address,
			"pickup_contact_person": frappe.db.get_single_value("EasyPost Settings", "default_pickup_contact")
			or frappe.session.user,
			"delivery_to_type": "Customer",
			"delivery_customer": get_customer(doc),
			"delivery_address_name": doc.shipping_address_name,
			"delivery_contact_name": doc.contact_person,
		}
	)
	# The estimate goes where the label goes.
	for field in (*FILLED_FIELDS, *REFERENCE_FIELDS, "ship_to_filled"):
		shipment.set(field, doc.get(field))
	for parcel in parcels:
		shipment.append("shipment_parcel", parcel)
	return shipment


def find_service_type(carrier: str, service_name: str) -> str | None:
	"""The Parcel Service Type that answers to this EasyPost carrier and service, or None."""
	for name in frappe.get_all("Parcel Service Type", filters={"enabled": 1}, pluck="name"):
		service = frappe.get_cached_doc("Parcel Service Type", name)
		if service.parcel_service.lower() == carrier.lower() and service_name in service.get_service_codes():
			return name
	return None


def get_info(quote: dict, rate: dict) -> str:
	parcels = _("{0} parcel(s) of {1} {2} in {3}").format(
		quote["boxes"], flt(quote["weight"], 2), quote["weight_uom"], quote["parcel_template"]
	)
	return _("{0} {1}, {2} {3}. {4}. Estimated on {5}.").format(
		rate["carrier"],
		rate["service_name"],
		flt(rate["total_price"], 2),
		rate["currency"],
		parcels,
		frappe.utils.format_datetime(now_datetime(), "yyyy-MM-dd HH:mm"),
	)


def get_order_fingerprint(doc) -> str:
	"""What the estimate was made for: the address, the items and who pays. A change makes it outdated."""
	address = (
		frappe.db.get_value(
			"Address",
			doc.shipping_address_name,
			["address_line1", "address_line2", "city", "state", "pincode", "country"],
			as_dict=True,
		)
		if doc.shipping_address_name
		else None
	)
	body = [
		address,
		sorted((row.item_code, flt(row.qty)) for row in doc.items),
		doc.get("bill_shipping_to"),
		doc.get("customer_shipping_account"),
	]
	return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
