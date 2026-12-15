# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
import frappe


def can_open_app() -> bool:
	"""Show the app on the apps screen only to users who can read its settings."""
	return bool(frappe.has_permission("EasyPost Settings", "read"))
