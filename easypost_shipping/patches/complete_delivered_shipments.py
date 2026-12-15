import frappe


def execute():
	"""Complete the Shipments that were delivered before the app set the Completed status.

	The daily job skips a Delivered Shipment, so nothing else would ever change their status.
	"""
	shipment = frappe.qb.DocType("Shipment")
	(
		frappe.qb.update(shipment)
		.set(shipment.status, "Completed")
		.where(shipment.docstatus == 1)
		.where(shipment.status == "Booked")
		.where(shipment.tracking_status == "Delivered")
	).run()
