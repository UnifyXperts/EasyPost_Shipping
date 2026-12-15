# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class ParcelServiceType(Document):
	def validate(self):
		for alias in self.parcel_service_type_alias:
			alias.parcel_service = self.parcel_service

	def get_service_codes(self) -> list[str]:
		"""EasyPost service codes this service answers to: its own code and its aliases."""
		return [self.parcel_service_type, *(a.parcel_type_alias for a in self.parcel_service_type_alias)]


def get_enabled_services(parcel_service: str | None = None) -> set[tuple[str, str]]:
	"""(carrier in lower case, EasyPost service code) for every enabled service and alias."""
	filters = {"enabled": 1}
	if parcel_service:
		filters["parcel_service"] = parcel_service

	services = set()
	for name in frappe.get_all("Parcel Service Type", filters=filters, pluck="name"):
		doc = frappe.get_cached_doc("Parcel Service Type", name)
		services.update((doc.parcel_service.lower(), code) for code in doc.get_service_codes())
	return services
