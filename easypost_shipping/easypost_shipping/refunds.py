# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""Refund the label of a cancelled Shipment, when the user asks for it.

EasyPost refunds one parcel at a time (POST /shipments/{id}/refund), so an Order is refunded parcel by
parcel. The refund is only a request: EasyPost, and the carrier, answer later. `refund_status` keeps the
answer, and a daily job updates it until it is final.
"""

import frappe
from frappe import _
from frappe.utils import escape_html

from easypost_shipping.easypost_shipping import payloads
from easypost_shipping.easypost_shipping.cancellations import (
	get_scanned_message,
	get_tracking_status_of,
	has_easypost_label,
)
from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.easypost_shipping.payloads import EASYPOST_PROVIDER
from easypost_shipping.easypost_shipping.tracking_statuses import SCANNED_STATUSES

REQUESTED = ("Submitted", "Refunded")


@frappe.whitelist(methods=["POST"])
def refund_label(shipment: str) -> str:
	"""Ask EasyPost to refund the label of a cancelled Shipment. Returns the refund status."""
	shipment_doc = frappe.get_doc("Shipment", shipment, for_update=True)
	shipment_doc.check_permission("cancel")
	check_can_refund(shipment_doc)

	client = get_easypost_client(shipment_doc.name)
	easypost_object = client.read(shipment_doc.shipment_id)
	if not easypost_object:
		frappe.throw(_("EasyPost does not know the label {0}.").format(frappe.bold(shipment_doc.shipment_id)))

	scan_status = get_tracking_status_of(easypost_object)
	if scan_status in SCANNED_STATUSES:
		frappe.throw(get_scanned_message(scan_status, "refund"), title=_("Parcel Is With the Carrier"))

	statuses = [
		client.refund(parcel["id"]).get("refund_status") for parcel in payloads.get_shipments(easypost_object)
	]
	refund_status = payloads.combine_refund_statuses(statuses)
	shipment_doc.db_set("refund_status", refund_status)
	shipment_doc.add_comment(
		"Comment",
		_("{0} asked EasyPost to refund the label. Status: {1}.").format(
			escape_html(frappe.session.user), refund_status
		),
	)

	if (shipment_doc.label_billed_to or "").startswith("Customer account"):
		frappe.msgprint(
			_("The customer's account paid for this label, so EasyPost may not return the money."),
			indicator="orange",
			alert=True,
		)
	return refund_status


def check_can_refund(doc):
	"""The checks that need no call to EasyPost."""
	if doc.docstatus != 2:
		frappe.throw(_("Cancel Shipment {0} first.").format(doc.name))
	if not has_easypost_label(doc) or not doc.shipment_id.startswith(("shp_", "order_")):
		frappe.throw(_("Shipment {0} has no label that EasyPost sold.").format(doc.name))
	if doc.refund_status in REQUESTED:
		frappe.throw(_("A refund was already asked for. Status: {0}.").format(doc.refund_status))
	if frappe.db.exists("Shipment", {"shipment_id": doc.shipment_id, "docstatus": 1}):
		frappe.throw(_("Another Shipment uses this label."))


def update_refund_statuses():
	"""Daily job. Update the refunds that EasyPost has not decided yet."""
	if not frappe.db.get_single_value("EasyPost Settings", "enabled"):
		return

	for name in frappe.get_all(
		"Shipment",
		filters={"docstatus": 2, "refund_status": "Submitted", "service_provider": EASYPOST_PROVIDER},
		pluck="name",
	):
		# Commit each Shipment, so one failure does not undo or stop the others.
		try:
			doc = frappe.get_doc("Shipment", name)
			easypost_object = get_easypost_client(name).read(doc.shipment_id)
			if easypost_object:
				doc.db_set(
					"refund_status",
					payloads.combine_refund_statuses(payloads.get_refund_statuses(easypost_object)),
				)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"EasyPost refund check failed for Shipment {name}")
