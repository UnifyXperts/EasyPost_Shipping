# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The Shipping Label section: what the TO part of the label shows, from the Quotation to the Shipment.

The fields have the same names on Quotation, Sales Order, Delivery Note, Sales Invoice and Shipment, so ERPNext
copies them from one document to the next. They are editable after submit, and on a Shipment until the label is
bought.

On each save of a draft, the app fills them from the Shipping Address and the Contact. It keeps the values that it
filled in `ship_to_filled`. A field whose value is not the one that the app filled was typed, also when it was
cleared, and stays. A new Shipping Address resets the whole label, and a new Contact resets the phone and the
email, typed or not. The city, the state, the ZIP and the country are read-only: they are filled again from the
Shipping Address on every save.

shipping.get_to_address sends these values to EasyPost. TaxJar still works out the tax from the Shipping Address,
so a state or ZIP in the label that differs from it gets a warning.
"""

import json

import frappe
from frappe import _

DOCTYPES = ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "Shipment")
# Label field: field of the Address.
ADDRESS_FIELDS = {
	"ship_to_address_line1": "address_line1",
	"ship_to_address_line2": "address_line2",
	"ship_to_city": "city",
	"ship_to_state": "state",
	"ship_to_pincode": "pincode",
	"ship_to_country": "country",
}
FILLED_FIELDS = ("ship_to_name", "ship_to_attention", *ADDRESS_FIELDS, "ship_to_phone", "ship_to_email")
# Read-only in the form. They are always the Shipping Address, so the tax and the label cannot differ. The street
# lines, the names, the phone and the email can be changed by the user.
# The person and the company on the Address (custom/address.json). They come before the Contact on the label.
RECIPIENT_FIELDS = ("first_name", "last_name", "company_name")
LOCKED_FIELDS = ("ship_to_city", "ship_to_state", "ship_to_pincode", "ship_to_country")
REFERENCE_FIELDS = ("label_reference", "label_po", "label_invoice", "label_department")
# The documents whose tax comes from the Shipping Address.
TAXED_DOCTYPES = ("Quotation", "Sales Order", "Sales Invoice")


def fill_ship_to(doc, method=None):
	"""Validate hook. Fill the label fields that nobody typed from the Shipping Address and the Contact."""
	if doc.docstatus != 0:
		return

	fresh = get_fresh_values(doc)
	if fresh is None:
		return

	filled = json.loads(doc.get("ship_to_filled") or "{}")
	reset = get_reset_fields(doc)
	for field, value in fresh.items():
		current = doc.get(field) or ""
		# Never filled: only an empty field is filled, so that a value from before stays.
		untouched = current == (filled.get(field) or "") if field in filled else not current
		if field in LOCKED_FIELDS or field in reset or untouched:
			doc.set(field, value)
	doc.ship_to_filled = json.dumps(fresh, sort_keys=True)
	warn_about_tax(doc)


def get_reset_fields(doc) -> set[str]:
	"""The fields that start again from the source, typed or not.

	A new Shipping Address resets the whole label. A new Contact resets the phone and the email.
	"""
	if doc.is_new():
		return set()

	address_field, contact_field = get_link_fields(doc)
	if doc.has_value_changed(address_field):
		return set(FILLED_FIELDS)
	if doc.has_value_changed(contact_field):
		return {"ship_to_phone", "ship_to_email"}
	return set()


def get_link_fields(doc) -> tuple[str, str]:
	if doc.doctype == "Shipment":
		return "delivery_address_name", "delivery_contact_name"
	return "shipping_address_name", "contact_person"


def warn_about_tax(doc, method=None):
	"""Say it when the label goes to another state or ZIP than the Shipping Address, which the tax is for.

	Also an on_update_after_submit hook, because the label fields can change after submit.
	"""
	if doc.doctype not in TAXED_DOCTYPES:
		return

	address = get_address(doc)
	if not address or not (doc.get("ship_to_state") or doc.get("ship_to_pincode")):
		return

	states = {(address.get(field) or "").strip().upper() for field in ("state", "taxjar_state_code")} - {""}
	label_state = (doc.get("ship_to_state") or "").strip().upper()
	label_zip = (doc.get("ship_to_pincode") or "").strip()[:5]
	other_state = bool(label_state) and label_state not in states
	other_zip = bool(label_zip) and label_zip != (address.get("pincode") or "").strip()[:5]
	if other_state or other_zip:
		frappe.msgprint(
			_(
				"The Shipping Label goes to another state or ZIP than the Shipping Address. The tax is worked out for the Shipping Address. Select the right Shipping Address if the tax must follow the label."
			),
			title=_("Check the Tax"),
			indicator="orange",
			alert=True,
		)


# What the form sends of an unsaved document, for get_form_label.
FORM_FIELDS = (
	"shipping_address_name",
	"contact_person",
	"customer_name",
	"custom_shipping_phone",
	"delivery_address_name",
	"delivery_contact_name",
	"delivery_customer",
	"custom_delivery_customer_name",
)


@frappe.whitelist()
def get_form_label(doctype: str, values: str | dict) -> dict:
	"""For the form: what the label fields are for the Shipping Address and the Contact that the user selected.

	The form shows it as soon as the user selects one, so that the read-only fields are not old until the save.
	Empty for an address or a contact that the user cannot read.
	"""
	if doctype not in DOCTYPES:
		frappe.throw(_("This does not work on {0}.").format(frappe.bold(doctype)))

	values = frappe.parse_json(values) if isinstance(values, str) else values
	if not isinstance(values, dict):
		frappe.throw(_("The values must be a set of values."))

	doc = frappe._dict({"doctype": doctype, **{key: values.get(key) for key in FORM_FIELDS}})
	address_field, contact_field = get_link_fields(doc)
	for link_doctype, name in (("Address", doc.get(address_field)), ("Contact", doc.get(contact_field))):
		if name and not frappe.has_permission(link_doctype, "read", name):
			return {}

	return get_fresh_values(doc) or {}


def get_fresh_values(doc) -> dict | None:
	"""What the label fields are from the Shipping Address and the Contact. None without a Shipping Address."""
	address = get_address(doc)
	if not address:
		return None

	contact = get_contact(doc)
	values = {field: address.get(source) or "" for field, source in ADDRESS_FIELDS.items()}
	values["ship_to_name"], values["ship_to_attention"] = get_recipient(doc, address, contact)
	# A Shopify order brings the phone of its shipping address (Shopify Integration, Sales Order only).
	values["ship_to_phone"] = (
		(doc.get("custom_shipping_phone") or "").strip()
		or contact.get("phone")
		or contact.get("mobile_no")
		or address.get("phone")
		or ""
	)
	values["ship_to_email"] = contact.get("email_id") or address.get("email_id") or ""
	return values


def get_recipient(doc, address: dict, contact: dict) -> tuple[str, str]:
	"""The Name and the Attention of the label.

	An Address with a person or a company gives both: the company, else the person, is the Name, and the person is
	the Attention. Shopify fills these fields from the Ship To of the order. Without them, the Name is the
	customer and the Attention is the Contact.
	"""
	person = join_names(address.get("first_name"), address.get("last_name"))
	company = (address.get("company_name") or "").strip()
	if person or company:
		return company or person, person

	name = get_customer_name(doc) or address.get("address_title") or ""
	return name, join_names(contact.get("first_name"), contact.get("last_name"))


def get_address(doc) -> dict | None:
	name = doc.get(get_link_fields(doc)[0])
	if not name:
		return None

	fields = [*ADDRESS_FIELDS.values(), *RECIPIENT_FIELDS, "address_title", "phone", "email_id"]
	if frappe.get_meta("Address").has_field("taxjar_state_code"):
		fields.append("taxjar_state_code")
	return frappe.db.get_value("Address", name, fields, as_dict=True)


def get_contact(doc) -> dict:
	name = doc.get(get_link_fields(doc)[1])
	if not name:
		return {}
	fields = ["first_name", "last_name", "phone", "mobile_no", "email_id"]
	return frappe.db.get_value("Contact", name, fields, as_dict=True) or {}


def get_customer_name(doc) -> str | None:
	if doc.doctype == "Shipment":
		if doc.get("custom_delivery_customer_name"):
			return doc.custom_delivery_customer_name
		if doc.get("delivery_customer"):
			return frappe.db.get_value("Customer", doc.delivery_customer, "customer_name")
		return None
	return doc.get("customer_name")


def join_names(*names: str | None) -> str:
	return " ".join(name.strip() for name in names if name and name.strip())
