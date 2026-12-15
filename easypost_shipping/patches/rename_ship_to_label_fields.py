import frappe
from frappe.modules.utils import sync_customizations

DOCTYPES = ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "Shipment")
OLD_FIELDS = ("is_dropship", "label_company", "label_attention")


def execute():
	"""Move Label Attention, else Label Company, into Ship To Name, and delete the drop-ship fields.

	The first version of the Shipping Label had a company and an attention, and a drop-ship flag on Address.
	The label now shows one name. A Ship To Name that has a value is kept. It can run twice.
	"""
	# Patches run before migrate syncs the customization files, and this one needs the new fields.
	sync_customizations("easypost_shipping")

	for doctype in DOCTYPES:
		move_name(doctype)
		for fieldname in OLD_FIELDS:
			delete_field(doctype, fieldname)
	delete_field("Address", "is_dropship_address")


def move_name(doctype: str):
	old = [field for field in ("label_attention", "label_company") if frappe.db.has_column(doctype, field)]
	if not old:
		return

	source = "COALESCE({})".format(", ".join(f"NULLIF(TRIM(`{field}`), '')" for field in old))
	# The doctype and the columns come from this patch, not from a user.
	frappe.db.sql(  # nosemgrep
		f"""UPDATE `tab{doctype}` SET ship_to_name = {source}
		WHERE (ship_to_name IS NULL OR ship_to_name = '') AND {source} IS NOT NULL"""
	)


def delete_field(doctype: str, fieldname: str):
	name = f"{doctype}-{fieldname}"
	if frappe.db.exists("Custom Field", name):
		frappe.delete_doc("Custom Field", name, force=True)
