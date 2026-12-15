# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""A label that was made outside ERPNext, for example on the carrier site with the customer's account.

EasyPost sells nothing here. The app asks EasyPost to track the code. The Shipment then books, tracks and
completes as any other Shipment, and Shopify gets its tracking.
"""

import re

import frappe
from frappe import _

from easypost_shipping.easypost_shipping import payloads
from easypost_shipping.easypost_shipping.easypost_client import get_easypost_client
from easypost_shipping.easypost_shipping.shipping import (
	get_delivery_notes,
	get_submitted_shipment,
	save_tracking,
	update_delivery_note,
)
from easypost_shipping.easypost_shipping.utils import show_error_alert

TRACKING_CODE = re.compile(r"[A-Za-z0-9]{6,40}")
# The carrier names that the EasyPost tracker API takes. For another carrier, EasyPost finds it from the code.
TRACKER_CARRIERS = {"fedex": "FedEx", "ups": "UPS", "usps": "USPS"}


@frappe.whitelist(methods=["POST"])
def record_outside_label(shipment: str, carrier: str, tracking_number: str) -> dict:
	"""Book a submitted Shipment with a label that was made outside ERPNext."""
	tracking_code = re.sub(r"\s", "", tracking_number or "")
	if not TRACKING_CODE.fullmatch(tracking_code):
		frappe.throw(
			_("{0} must have 6 to 40 letters or digits.").format(frappe.bold(_("Tracking Number"))),
			title=_("Tracking Number Not Valid"),
		)
	if not frappe.db.exists("Parcel Service", carrier):
		frappe.throw(_("{0} is not a Parcel Service.").format(frappe.bold(frappe.utils.escape_html(carrier))))

	# The row lock makes a second click wait, then fail on the shipment_id check.
	shipment_doc = get_submitted_shipment(shipment, for_update=True)
	if shipment_doc.shipment_id:
		frappe.throw(_("Shipment {0} is already booked.").format(shipment_doc.name))

	tracker = get_easypost_client(shipment_doc.name).create_tracker(
		tracking_code, TRACKER_CARRIERS.get(carrier.lower())
	)
	booking = payloads.get_tracker_booking(tracker, carrier)
	shipment_doc.db_set(
		{
			**booking,
			"status": "Booked",
			"label_billed_to": _("Label made outside ERPNext, entered by {0}").format(frappe.session.user),
		}
	)

	# The label exists now, so a failure here must not undo the booking.
	try:
		update_delivery_note(get_delivery_notes(shipment_doc), shipment_info=booking)
		# db_set fires no document event, so other apps hook on_booked to see the booking.
		shipment_doc.run_method("on_booked")
		save_tracking(shipment_doc, payloads.get_tracking_data(tracker))
	except Exception:
		show_error_alert("updating the Delivery Notes")

	return booking
