# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""What cancelling a Shipment that has a label means.

ERPNext only sets the status to Cancelled. The label stays bought, the Delivery Notes keep its tracking,
and the parcel may be on its way. So the app checks where the parcel is before it cancels, and cleans up
after. It never refunds by itself: the cancelled Shipment has a Refund Label button (refunds.py).
"""

import frappe
from frappe import _
from frappe.utils import escape_html, get_link_to_form

from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.easypost_shipping.payloads import EASYPOST_PROVIDER, get_tracking_data
from easypost_shipping.easypost_shipping.tracking_statuses import SCANNED_STATUSES

UNKNOWN = "Unknown"
# What shipping.update_delivery_note writes on a Delivery Note for a label.
DELIVERY_NOTE_FIELDS = [
	"delivery_type",
	"parcel_service",
	"parcel_service_type",
	"tracking_number",
	"tracking_url",
	"tracking_status",
	"tracking_status_info",
]


def before_cancel(doc, method=None):
	"""Shipment hook. A parcel that the carrier has cannot be cancelled away."""
	if not has_easypost_label(doc):
		return

	if not frappe.db.get_single_value("EasyPost Settings", "enabled"):
		frappe.msgprint(_("EasyPost is off, so the parcel was not checked."), indicator="orange", alert=True)
		return

	status = get_live_tracking_status(doc)
	if status in SCANNED_STATUSES:
		frappe.throw(get_scanned_message(status, "cancel"), title=_("Parcel Is With the Carrier"))


def on_cancel(doc, method=None):
	"""Shipment hook. Clear the Delivery Notes, and say what is left to do."""
	if not has_easypost_label(doc):
		return

	clear_delivery_note_tracking(doc)
	if doc.shipment_id.startswith("trk_"):
		message = _("The label was made elsewhere. Cancel it on the carrier site.")
	else:
		message = _(
			"The label {0} is still bought. If the parcel was not scanned, click Refund Label on this Shipment."
		).format(frappe.bold(escape_html(doc.awb_number or doc.shipment_id)))
	frappe.msgprint(message, indicator="orange", alert=True)

	if doc.get("shopify_fulfillments"):
		frappe.msgprint(
			_("Shopify already has the tracking number {0}. Change it in Shopify.").format(
				frappe.bold(escape_html(doc.awb_number or ""))
			),
			indicator="orange",
			alert=True,
		)


def warn_about_old_label(doc):
	"""An amended Shipment starts without a label. Remind the user of the label of the cancelled one."""
	if not doc.amended_from:
		return

	old = frappe.db.get_value(
		"Shipment", doc.amended_from, ["shipment_id", "refund_status", "service_provider"], as_dict=True
	)
	if (
		old
		and old.service_provider == EASYPOST_PROVIDER
		and old.shipment_id
		and not old.shipment_id.startswith("trk_")
		and not old.refund_status
	):
		frappe.msgprint(
			_(
				"The cancelled Shipment {0} still has a bought label. Refund it before you buy a new one."
			).format(get_link_to_form("Shipment", doc.amended_from)),
			indicator="orange",
			alert=True,
		)


def get_live_tracking_status(doc) -> str:
	"""The Tracking Status that EasyPost reports now. It throws when EasyPost cannot be reached."""
	return get_tracking_status_of(get_easypost_client(doc.name).read(doc.shipment_id))


def get_tracking_status_of(easypost_object: dict | None) -> str:
	data = get_tracking_data(easypost_object) if easypost_object else None
	return data["tracking_status"] if data else UNKNOWN


def get_scanned_message(status: str, action: str) -> str:
	if action == "cancel":
		intro = _("The carrier has this parcel ({0}). Cancelling the Shipment does not stop it.")
	else:
		intro = _("The carrier has this parcel ({0}). EasyPost cannot refund a label that is in use.")

	if status == "Delivered":
		tail = _("Make a Sales Return on the Delivery Note.")
	else:
		tail = _("Ask the carrier to intercept it, or wait for delivery and make a Sales Return.")
	return f"{intro.format(status)} {tail}"


def has_easypost_label(doc) -> bool:
	return bool(doc.shipment_id) and doc.service_provider == EASYPOST_PROVIDER


def clear_delivery_note_tracking(doc):
	"""Remove the label from the Delivery Notes, but only where it is still this Shipment's label."""
	if not doc.awb_number:
		return

	for note in {row.delivery_note for row in doc.shipment_delivery_note if row.delivery_note}:
		if frappe.db.get_value("Delivery Note", note, "tracking_number") == doc.awb_number:
			frappe.db.set_value(
				"Delivery Note", note, dict.fromkeys(DELIVERY_NOTE_FIELDS), update_modified=False
			)
