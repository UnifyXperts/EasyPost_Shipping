import frappe


def execute():
	"""A Single DocType does not get the default of a new field on an existing site."""
	if not frappe.db.get_single_value("EasyPost Settings", "label_size"):
		frappe.db.set_single_value("EasyPost Settings", "label_size", "4x6")
