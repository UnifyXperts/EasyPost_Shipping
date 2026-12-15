import frappe

# The values before Tracking Status followed EasyPost. EasyPost says more than these did, so the
# next tracking update can change the new value.
OLD_TO_NEW = {"In Progress": "In Transit", "Returned": "Return to Sender", "Lost": "Failure"}


def execute():
	"""Use the EasyPost statuses, and drop a status from a Shipment that has no label."""
	for doctype in ("Shipment", "Delivery Note"):
		if not frappe.db.has_column(doctype, "tracking_status"):
			continue

		table = frappe.qb.DocType(doctype)
		for old, new in OLD_TO_NEW.items():
			frappe.qb.update(table).set(table.tracking_status, new).where(table.tracking_status == old).run()

	shipment = frappe.qb.DocType("Shipment")
	(
		frappe.qb.update(shipment)
		.set(shipment.tracking_status, None)
		.set(shipment.tracking_status_info, None)
		.where(shipment.tracking_status.isnotnull() & (shipment.tracking_status != ""))
		.where(shipment.shipment_id.isnull() | (shipment.shipment_id == ""))
	).run()
