import frappe
from frappe.modules.utils import sync_customizations

from easypost_shipping.easypost_shipping.sales_orders import get_order_details, get_sales_orders

OLD_FIELD = "Shipment-custom_sales_order_references"


def execute():
	"""Link the Shipments that were saved before the Sales Order link existed, and delete the text field.

	The Sales Order is the first one of the Delivery Notes. A Sales Order that somebody linked already stays.
	The Customer PO and the Marketplace Order ID come from it. The values are written to the database as they
	are, because a submitted Shipment cannot be saved. It can run twice.
	"""
	# Patches run before migrate syncs the customization files, and this one needs the new fields.
	sync_customizations("easypost_shipping")

	for shipment in frappe.get_all("Shipment", fields=["name", "custom_sales_order"]):
		sales_order = shipment.custom_sales_order or next(
			iter(get_sales_orders(get_delivery_notes(shipment.name))), None
		)
		if not sales_order:
			continue

		details = get_order_details(sales_order)
		frappe.db.set_value(
			"Shipment",
			shipment.name,
			{
				"custom_sales_order": sales_order,
				"custom_customer_po": details["customer_po"],
				"custom_marketplace_order_id": details["marketplace_order_id"],
			},
			update_modified=False,
		)

	if frappe.db.exists("Custom Field", OLD_FIELD):
		frappe.delete_doc("Custom Field", OLD_FIELD, force=True)


def get_delivery_notes(shipment: str) -> list[str]:
	return frappe.get_all(
		"Shipment Delivery Note",
		filters={"parent": shipment, "parenttype": "Shipment", "delivery_note": ["is", "set"]},
		pluck="delivery_note",
		order_by="idx asc",
	)
