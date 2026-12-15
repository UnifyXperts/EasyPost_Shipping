# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""The Tracking Status of a Shipment is the status that EasyPost reports for its trackers.

The custom/shipment.json export holds the same list as the options of the field.
"""

# EasyPost tracker status -> label. The order is the order of the options on the Shipment.
TRACKING_STATUSES = {
	"unknown": "Unknown",
	"pre_transit": "Pre-Transit",
	"in_transit": "In Transit",
	"out_for_delivery": "Out for Delivery",
	"available_for_pickup": "Available for Pickup",
	"delivered": "Delivered",
	"return_to_sender": "Return to Sender",
	"failure": "Failure",
	"cancelled": "Cancelled",
	"error": "Error",
}
TRACKING_STATUS_OPTIONS = "\n" + "\n".join(TRACKING_STATUSES.values())

# After these, the parcels do not move any more, so the daily job stops asking EasyPost.
FINAL_STATUSES = ("Delivered", "Return to Sender", "Cancelled")

# The carrier has the parcel. A label cannot be refunded, and a Shipment cannot be cancelled in its name.
SCANNED_STATUSES = ("In Transit", "Out for Delivery", "Available for Pickup", "Delivered")

# A parcel that is further along the route has a higher index.
ROUTE = ["unknown", "pre_transit", "in_transit", "out_for_delivery", "available_for_pickup", "delivered"]
# A problem on any parcel is the status of the Shipment. The first one found wins.
PROBLEMS = ["return_to_sender", "failure", "error", "cancelled"]


def get_tracking_status(statuses: list[str | None]) -> str:
	"""One Tracking Status for all parcels of a Shipment.

	A problem on any parcel wins. Otherwise the Shipment is as far along as its slowest parcel, so it
	is Delivered only when every parcel is delivered.
	"""
	known = [status if status in TRACKING_STATUSES else "unknown" for status in statuses] or ["unknown"]
	for problem in PROBLEMS:
		if problem in known:
			return TRACKING_STATUSES[problem]

	return TRACKING_STATUSES[min(known, key=ROUTE.index)]
