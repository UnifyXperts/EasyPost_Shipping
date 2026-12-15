# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""Email the tracking of each Shipment to the customer, once a day at the time in EasyPost Settings.

The label is bought with db_set, which runs no document hooks. So a Notification on Shipment would miss it.
A job runs every 10 minutes, finds the time of the settings, and sends each Shipment that was not emailed.
The tracking numbers of the last email are on the Shipment (`tracking_email_awb`). A Shipment is pending when
they differ from the tracking numbers now. So an amended Shipment, which has new numbers, gets a new email, and
a cancelled Shipment gets none.
"""

import frappe
from frappe import _
from frappe.core.doctype.communication.email import make
from frappe.utils import add_days, cint, escape_html, flt, get_time, get_url, now_datetime, today

from easypost_shipping.easypost_shipping.sales_orders import get_sales_orders
from easypost_shipping.easypost_shipping.tracking_statuses import FINAL_STATUSES

TEMPLATE = "EasyPost Tracking Email"
TEMPLATE_FILE = "templates/tracking_email.html"
SUBJECT = "Your order {{ sales_orders or doc.name }} has shipped"
BATCH_SIZE = 100
DEFAULT_TRIES = 3


def send_due_emails():
	"""Cron job, every 10 minutes. Sends once a day, at the first run after the time in the settings."""
	settings = frappe.get_cached_doc("EasyPost Settings")
	if not is_due(settings):
		return

	# Set first, so that a slow run is not started again by the next tick.
	frappe.db.set_single_value("EasyPost Settings", "tracking_emails_last_run", today())
	frappe.db.commit()  # nosemgrep

	pending = get_pending_shipments(cint(settings.tracking_email_lookback_days), get_max_tries(settings))
	for shipment in pending:
		try:
			send_tracking_email(shipment)
			frappe.db.commit()  # nosemgrep
		except Exception:  # one bad Shipment must not stop the rest
			frappe.db.rollback()
			frappe.log_error(title=f"Tracking Email Failed: {shipment}")


def is_due(settings) -> bool:
	if not (settings.enabled and settings.send_tracking_emails and settings.tracking_email_template):
		return False

	# The tracking numbers of the test environment are not real.
	if settings.use_test_environment or not settings.tracking_email_time:
		return False

	if str(settings.tracking_emails_last_run) == today():
		return False

	return now_datetime().time() >= get_time(settings.tracking_email_time)


def get_max_tries(settings) -> int:
	"""How often a failed email is tried for one tracking number. A blank setting is the default, 0 is one."""
	return max(
		cint(settings.tracking_email_max_tries)
		if settings.tracking_email_max_tries is not None
		else DEFAULT_TRIES,
		1,
	)


def get_pending_shipments(lookback_days: int, max_tries: int = DEFAULT_TRIES) -> list[str]:
	"""Submitted Shipments with tracking that the customer was not told about, oldest first.

	A Shipment that failed is tried again on the next day, but not more than `max_tries` times for one tracking
	number. One without an Email Address that was told so is left alone until it has one.
	"""
	shipments = frappe.get_all(
		"Shipment",
		filters={
			"docstatus": 1,
			"awb_number": ["is", "set"],
			"modified": [">=", add_days(today(), -max(lookback_days, 1))],
			"tracking_status": ["not in", FINAL_STATUSES],
		},
		fields=[
			"name",
			"awb_number",
			"tracking_email_awb",
			"tracking_email_address",
			"tracking_email_status",
			"tracking_email_tries",
			"tracking_email_tried_awb",
		],
		order_by="creation asc",
	)
	return [row.name for row in shipments if is_pending(row, max_tries)][:BATCH_SIZE]


def is_pending(row, max_tries: int) -> bool:
	if row.awb_number == row.tracking_email_awb:
		return False

	if not row.tracking_email_address and row.tracking_email_status == "Failed":
		return False  # the Shipment says so already. It is tried again when it has an address.

	# The tries belong to one tracking number. A new label starts again.
	tries = cint(row.tracking_email_tries) if row.tracking_email_tried_awb == row.awb_number else 0
	return tries < max_tries


@frappe.whitelist(methods=["POST"])
def send_tracking_email_now(shipment: str) -> str:
	"""The Send Tracking Email button. It sends again, also for a Shipment that was sent or skipped."""
	frappe.has_permission("Shipment", "write", shipment, throw=True)
	if frappe.db.get_single_value("EasyPost Settings", "use_test_environment"):
		frappe.throw(_("The tracking numbers of the test environment are not real. No email is sent."))

	return send_tracking_email(shipment, force=True)


def send_tracking_email(shipment: str, force: bool = False) -> str:
	"""Send the email and save the result on the Shipment. Returns Sent, Failed or Skipped."""
	doc = frappe.get_doc("Shipment", shipment, for_update=True)
	if doc.docstatus != 1 or not doc.awb_number:
		frappe.throw(_("Shipment {0} has no tracking number yet.").format(doc.name))

	if not force and doc.awb_number == doc.tracking_email_awb:
		return doc.tracking_email_status

	marketplace = get_marketplace(doc)
	if marketplace and not force:
		# The marketplace emails its customer itself, and this order is not sent again.
		return save_result(
			doc,
			"Skipped",
			_("The order is from {0}. The marketplace sends its own email.").format(marketplace),
			done=True,
		)

	if not doc.tracking_email_address:
		# Not a fault of the system, and not tried again until the Shipment has an address: no Error Log.
		return save_result(doc, "Failed", _("The Shipment has no Email Address."))

	try:
		make_email(doc)
	except Exception as e:  # the reason goes to the Shipment, the traceback to the Error Log
		return save_result(doc, "Failed", str(e), log=True, count=True)

	return save_result(doc, "Sent", None, done=True)


def make_email(doc):
	template = frappe.get_doc(
		"Email Template", frappe.db.get_single_value("EasyPost Settings", "tracking_email_template")
	)
	context = get_context(doc)
	make(
		doctype="Shipment",
		name=doc.name,
		subject=template.get_formatted_subject(context),
		content=template.get_formatted_response(context),
		recipients=[doc.tracking_email_address],
		send_email=True,
		email_template=template.name,
		raw_html=bool(template.use_html),
		now=True,
	)


def save_result(
	doc, status: str, note: str | None, done: bool = False, log: bool = False, count: bool = False
) -> str:
	values = {
		"tracking_email_status": status,
		"tracking_email_note": note,
		"tracking_email_sent_on": now_datetime() if status == "Sent" else doc.tracking_email_sent_on,
	}
	if done:
		values["tracking_email_awb"] = doc.awb_number  # a Failed email stays pending
	if count:
		# The tries belong to one tracking number.
		tries = cint(doc.tracking_email_tries) if doc.tracking_email_tried_awb == doc.awb_number else 0
		values.update({"tracking_email_tries": tries + 1, "tracking_email_tried_awb": doc.awb_number})
	elif done:
		values.update({"tracking_email_tries": 0, "tracking_email_tried_awb": None})

	doc.db_set(values, update_modified=False)
	if log:
		frappe.log_error(
			title=f"Tracking Email Failed: {doc.name}", message=f"{note}\n\n{frappe.get_traceback()}"
		)
	return status


def get_marketplace(doc) -> str | None:
	"""The marketplace of the Sales Orders on the Shipment, or None. Needs the Marketplace field of the Sales Order."""
	if not frappe.get_meta("Sales Order").has_field("marketplace"):
		return None

	delivery_notes = [row.delivery_note for row in doc.shipment_delivery_note if row.delivery_note]
	if not delivery_notes:
		return None

	marketplaces = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": ["in", delivery_notes], "against_sales_order": ["is", "set"]},
		pluck="against_sales_order",
	)
	if not marketplaces:
		return None

	found = frappe.get_all(
		"Sales Order",
		filters={"name": ["in", marketplaces], "marketplace": ["is", "set"]},
		pluck="marketplace",
		limit=1,
	)
	return found[0] if found else None


def get_context(doc) -> dict:
	"""The values that the Email Template can use, next to the fields of the Shipment as `doc`."""
	company = doc.pickup_company
	company_details = (
		frappe.db.get_value(
			"Company", company, ["company_name", "company_logo", "email", "website"], as_dict=True
		)
		if company
		else None
	) or frappe._dict()
	logo = company_details.company_logo

	previous = doc.tracking_email_awb if doc.tracking_email_status == "Sent" else None
	return {
		"doc": doc,
		"customer_name": doc.custom_delivery_customer_name or doc.delivery_to or "",
		"sales_orders": ", ".join(
			get_sales_orders([row.delivery_note for row in doc.shipment_delivery_note])
		),
		"carrier": doc.carrier,
		"tracking": get_tracking(doc.awb_number, doc.tracking_url),
		"previous_tracking": previous if previous != doc.awb_number else None,
		"items": get_items(doc),
		"company_name": company_details.company_name or company or "",
		"company_logo_url": get_url(logo) if logo else None,
		"company_email": company_details.email,
		"company_website": company_details.website,
	}


def get_tracking(awb_number: str, tracking_url: str | None) -> list[dict]:
	"""One entry for each parcel. A link goes with a number only when the counts match, as for Shopify."""
	numbers = [number.strip() for number in awb_number.split(",") if number.strip()]
	urls = [url.strip() for url in (tracking_url or "").split(",") if url.strip()]
	if len(urls) != len(numbers):
		urls = [None] * len(numbers)
	return [{"number": number, "url": url} for number, url in zip(numbers, urls, strict=True)]


def get_items(doc) -> list[dict]:
	return [
		{
			"item_code": row.item_code,
			"item_name": row.item_name,
			"qty": f"{flt(row.qty):g}",
			"uom": row.uom,
		}
		for row in doc.shipment_items
	]


def set_email_address(doc, method=None):
	"""Shipment validate hook. Copy the email of the selected Contact, else of the Customer Address, into the Email Address.

	A value that somebody typed stays, until the delivery address or contact changes.
	"""
	if doc.docstatus != 0 or doc.delivery_to_type != "Customer":
		return

	changed = (
		doc.is_new()
		or doc.has_value_changed("delivery_address_name")
		or doc.has_value_changed("delivery_contact_name")
	)
	if doc.tracking_email_address and not changed:
		return

	address_email = (
		frappe.db.get_value("Address", doc.delivery_address_name, "email_id")
		if doc.delivery_address_name
		else None
	)
	doc.tracking_email_address = doc.delivery_contact_email or address_email or doc.tracking_email_address


def ensure_template():
	"""Make the default Email Template once, and choose it in the settings. A template that somebody edited stays."""
	if not frappe.db.exists("Email Template", TEMPLATE):
		# A fixed file of this app, not a path from a user.
		with open(frappe.get_app_path("easypost_shipping", TEMPLATE_FILE)) as html:  # nosemgrep
			frappe.get_doc(
				{
					"doctype": "Email Template",
					"__newname": TEMPLATE,
					"subject": SUBJECT,
					"reference_doctype": "Shipment",
					"use_html": 1,
					"response_html": html.read(),
				}
			).insert(ignore_permissions=True)

	if not frappe.db.get_single_value("EasyPost Settings", "tracking_email_template"):
		frappe.db.set_single_value("EasyPost Settings", "tracking_email_template", TEMPLATE)


def escape(value) -> str:
	return escape_html(value or "")
