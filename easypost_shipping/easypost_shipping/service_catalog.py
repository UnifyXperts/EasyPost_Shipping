# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The Parcel Service Types: the services of each carrier that the Shipping Service fields offer.

Sync Carrier Accounts reads the service levels of the synced carriers from EasyPost (GET /metadata/carriers)
and makes a Parcel Service Type for each one. EasyPost does not say that these names are the service names of
its rates. So each service that a rate quotes is also added, before the rates are filtered by the enabled
services, and a rate is never hidden because its service is missing. A service that is there already is not
changed, so a service that somebody disabled stays disabled.
"""

import frappe

from easypost_shipping.easypost_shipping.doctype.easypost_settings.easypost_settings import (
	make_parcel_service,
)

# FedEx Ground goes to businesses. For a home address, FedEx quotes Home Delivery in its place. A service that
# is locked to FedEx Ground must accept both, or a home address could not be shipped.
DEFAULT_ALIASES = {"FEDEX_GROUND": ["GROUND_HOME_DELIVERY"]}


def add_carrier_services(accounts: list[dict], carriers: list[dict]) -> int:
	"""Make the services of each synced carrier. Returns how many are new.

	`carriers` is the metadata of EasyPost. A carrier matches a carrier account by its type (for example
	FedexAccount), and gets the carrier name of the account, which is its Parcel Service.
	"""
	names = {account.get("type"): account.get("readable") or account.get("type") for account in accounts}
	added = 0
	for carrier in carriers:
		name = names.get(carrier.get("type"))
		if not name:
			continue

		for level in carrier.get("service_levels") or []:
			description = level.get("human_readable") or level.get("description")
			added += make_service_type(name, level.get("name"), description)
	return added


def add_quoted_services(rates: list[dict]) -> int:
	"""Make a service for each rate whose carrier and service are not there yet. Returns how many are new."""
	added = 0
	for rate in rates:
		added += make_service_type(rate.get("carrier"), rate.get("service"))
	return added


def make_service_type(carrier: str | None, service: str | None, description: str | None = None) -> int:
	"""Make one enabled Parcel Service Type, and its Parcel Service. Returns 1 when it is new, else 0."""
	if not carrier or not service:
		return 0

	if frappe.db.exists("Parcel Service Type", {"parcel_service": carrier, "parcel_service_type": service}):
		return 0

	make_parcel_service(carrier)
	frappe.get_doc(
		doctype="Parcel Service Type",
		parcel_service=carrier,
		parcel_service_type=service,
		description=description,
		enabled=1,
		parcel_service_type_alias=[
			{"parcel_type_alias": alias} for alias in DEFAULT_ALIASES.get(service, [])
		],
	).insert(ignore_permissions=True)
	return 1


def get_carriers(answer) -> list[dict]:
	"""The metadata of each carrier. EasyPost does not say if the answer is a list or an object that holds one."""
	if isinstance(answer, list):
		return answer
	if isinstance(answer, dict):
		return answer.get("carriers") or []
	return []
