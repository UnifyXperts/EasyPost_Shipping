import frappe

from easypost_shipping.easypost_shipping.service_catalog import DEFAULT_ALIASES


def execute():
	"""Let the FedEx Ground service accept Home Delivery too, so that a label for a home address can be bought.

	The service types that were made before this patch have no alias. It can run twice.
	"""
	for service, aliases in DEFAULT_ALIASES.items():
		for name in frappe.get_all("Parcel Service Type", {"parcel_service_type": service}, pluck="name"):
			doc = frappe.get_doc("Parcel Service Type", name)
			known = {row.parcel_type_alias for row in doc.parcel_service_type_alias}
			missing = [alias for alias in aliases if alias not in known]
			for alias in missing:
				doc.append("parcel_service_type_alias", {"parcel_type_alias": alias})
			if missing:
				doc.save(ignore_permissions=True)
