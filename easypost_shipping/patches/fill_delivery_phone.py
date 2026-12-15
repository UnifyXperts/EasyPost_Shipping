import frappe
from frappe.modules.utils import sync_customizations

from easypost_shipping.easypost_shipping.delivery_phones import get_address_phone, get_contact_phone


def execute():
	"""Fill the Phone of the Shipments that were saved before the field existed.

	The number is the one that set_delivery_phone gives a new Shipment: the phone of the Contact, else of the
	Address. It is written to the database as it is, because a submitted Shipment cannot be saved. A Shipment
	that has a Phone already, or whose Contact and Address have none, is not changed. A Shipment that has a
	label shows the number of the Contact now, which can differ from the number on the label.
	"""
	# Patches run before migrate syncs the customization files, and this one needs the field.
	sync_customizations("easypost_shipping")

	shipments = frappe.get_all(
		"Shipment",
		filters={"delivery_to_type": "Customer", "delivery_contact_phone": ["is", "not set"]},
		fields=["name", "delivery_contact_name", "delivery_address_name"],
	)
	for shipment in shipments:
		phone = get_contact_phone(shipment.delivery_contact_name) or get_address_phone(
			shipment.delivery_address_name
		)
		if phone:
			frappe.db.set_value(
				"Shipment", shipment.name, "delivery_contact_phone", phone, update_modified=False
			)
