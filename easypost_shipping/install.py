"""Install and migrate steps.

The custom fields and static Property Setters of this app are not made here. They are the files in
`easypost_shipping/custom/`, and `bench migrate` syncs them. To change one, edit it in Customize Form,
then click Export Customizations in developer mode. Set Module to Export to Easypost Shipping, tick
Sync on Migrate and Apply Module Export Filter.

What stays here depends on EasyPost Settings, so a file cannot hold it.
"""

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.utils import escape_html

from easypost_shipping.easypost_shipping.tracking_emails import ensure_template

MODULE = "Easypost Shipping"
# The HTML fields in custom/shipment.json and custom/shipment_parcel_template.json. They say which
# units the forms use, because the core labels say kg and cm.
PARCEL_UNITS_FIELD = "easypost_parcel_units"
TEMPLATE_UNITS_FIELD = "easypost_template_units"
DEFAULT_UNITS = {"parcel_weight_uom": "Pound", "parcel_length_uom": "Inch"}
UNIT_WORDS = {
	"pound": "pounds",
	"ounce": "ounces",
	"kg": "kilograms",
	"gram": "grams",
	"inch": "inches",
	"foot": "feet",
	"centimeter": "centimeters",
	"meter": "meters",
}


def after_install():
	after_migrate()


def after_migrate():
	set_default_units()
	set_parcel_units_note()
	ensure_template()


def set_default_units():
	"""Fill empty unit settings with Pound and Inch, but only when the site has those UOMs.

	The DocType has no default for these Link fields. On install, Frappe saves each Single once and
	checks its links, so a default UOM that the site does not have stops the install.
	"""
	for fieldname, uom in DEFAULT_UNITS.items():
		if not frappe.db.get_single_value("EasyPost Settings", fieldname) and frappe.db.exists("UOM", uom):
			frappe.db.set_single_value("EasyPost Settings", fieldname, uom)


def set_parcel_units_note(settings=None):
	"""Write the units from EasyPost Settings into the notes on the Shipment and Parcel Template forms.

	A Property Setter holds each text. Changing the Custom Field would alter the table, and MariaDB
	commits on every table change.
	"""
	settings = settings or frappe.get_single("EasyPost Settings")
	length = unit_word(settings.parcel_length_uom or "Inch")
	weight = unit_word(settings.parcel_weight_uom or "Pound")

	set_note(
		"Shipment",
		PARCEL_UNITS_FIELD,
		f"Parcel lengths are in {length}. Parcel weights and Total Weight are in {weight}.",
	)
	set_note(
		"Shipment Parcel Template",
		TEMPLATE_UNITS_FIELD,
		f"Lengths are in {length}. Weight is the weight of the empty box, in {weight}.",
	)


def set_note(doctype: str, fieldname: str, text: str):
	set_property(
		doctype, fieldname, "options", f'<p class="text-muted small">{escape_html(text)}</p>', "Text"
	)


def set_property(doctype: str, fieldname: str, property: str, value: str, property_type: str):
	"""A Property Setter with the module of this app. Frappe gives make_property_setter no module argument."""
	setter = make_property_setter(
		doctype, fieldname, property, value, property_type, validate_fields_for_doctype=False
	)
	frappe.db.set_value("Property Setter", setter.name, "module", MODULE, update_modified=False)


def unit_word(uom: str) -> str:
	return UNIT_WORDS.get(uom.lower(), uom)
