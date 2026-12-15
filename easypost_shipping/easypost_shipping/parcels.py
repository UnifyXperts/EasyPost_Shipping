# Copyright (c) 2026, UnifyXperts and contributors
# For license information, please see license.txt
"""Build Shipment Parcel rows from what was actually packed."""

import frappe
from frappe import _
from frappe.utils.data import flt

from easypost_shipping.easypost_shipping.doctype.easypost_settings.easypost_settings import get_factor
from easypost_shipping.easypost_shipping.payloads import OUNCES_PER

TEMPLATE = "Shipment Parcel Template"


@frappe.whitelist()
def get_parcels(delivery_notes: str | list, parcel_template: str | None = None) -> list[dict]:
	"""One parcel per submitted Packing Slip, else one parcel for the whole Delivery Note(s).

	Weights and sizes are in the EasyPost Settings parcel units. A Parcel Template is the box: its
	size fills each parcel and its weight is the empty box. Without one, the size is left for the user
	and Box Tare Weight is the empty box.
	"""
	delivery_notes = frappe.parse_json(delivery_notes) if isinstance(delivery_notes, str) else delivery_notes
	for name in delivery_notes:
		frappe.has_permission("Delivery Note", "read", name, throw=True)

	settings = frappe.get_cached_doc("EasyPost Settings")
	converter = WeightConverter(settings.parcel_weight_uom or "Pound")
	box = Box.from_template(parcel_template) if parcel_template else Box(tare=flt(settings.box_tare_weight))

	slips = frappe.get_all(
		"Packing Slip",
		filters={"delivery_note": ["in", delivery_notes], "docstatus": 1},
		fields=["name", "gross_weight_pkg", "net_weight_pkg", "gross_weight_uom", "net_weight_uom"],
		order_by="from_case_no asc",
	)
	if slips:
		return [box.parcel(get_slip_weight(slip, converter, box.tare)) for slip in slips]

	items = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": ["in", delivery_notes]},
		fields=["item_code", "total_weight", "weight_uom"],
	)
	missing = sorted({i.item_code for i in items if not flt(i.total_weight)})
	if missing:
		frappe.msgprint(
			_("No weight on items {0}. Set Weight Per Unit on the Item.").format(", ".join(missing)),
			indicator="orange",
			alert=True,
		)
	weight = sum(converter.convert(i.total_weight, i.weight_uom) for i in items)
	return [box.parcel(weight + box.tare)]


def get_slip_weight(slip, converter: "WeightConverter", tare: float) -> float:
	# ERPNext copies the net weight into an empty gross weight. Only a gross weight above the net
	# weight was weighed with the box, so only then is the tare already in it.
	net = converter.convert(slip.net_weight_pkg, slip.net_weight_uom)
	gross = converter.convert(slip.gross_weight_pkg, slip.gross_weight_uom or slip.net_weight_uom)
	return gross if gross > net else net + tare


class Box:
	"""The box that the goods ship in: its size and its empty weight, in the settings units."""

	def __init__(self, length: float = 0, width: float = 0, height: float = 0, tare: float = 0):
		self.length, self.width, self.height, self.tare = length, width, height, tare

	@classmethod
	def from_template(cls, template: str) -> "Box":
		# Stock Manager can select a template but not read it. Only these four values are needed.
		frappe.has_permission(TEMPLATE, "select", template, throw=True)
		size = frappe.db.get_value(TEMPLATE, template, ["length", "width", "height", "weight"], as_dict=True)
		if not size:
			frappe.throw(_("Parcel Template {0} does not exist.").format(frappe.bold(template)))
		return cls(flt(size.length), flt(size.width), flt(size.height), flt(size.weight))

	def parcel(self, weight: float) -> dict:
		return {
			"weight": round(weight, 2),
			"length": self.length,
			"width": self.width,
			"height": self.height,
			"count": 1,
		}


class WeightConverter:
	def __init__(self, target_uom: str):
		self.target_uom = target_uom
		self.target_ounces = get_factor(target_uom, "Ounce", OUNCES_PER)

	def convert(self, value, uom: str | None) -> float:
		if not flt(value):
			return 0
		if not uom:
			frappe.throw(_("A weight of {0} has no Weight UOM.").format(value))
		return flt(value) * get_factor(uom, "Ounce", OUNCES_PER) / self.target_ounces
