import frappe
from frappe.modules.utils import sync_customizations
from frappe.utils import flt

from easypost_shipping.easypost_shipping.shipment_items import get_items

OLD_COLUMNS = ["item_code", "qty", "uom", "total_weight", "weight_uom"]


def execute():
	"""Move the items of the Delivery Note table into the Items table, and keep one row for each Delivery Note.

	Create > Shipment used to make one row for each item, with the item amount as the Value, and this app put
	the item columns in each row. ERPNext now keeps one row for each Delivery Note and refuses the same note
	twice. A merged row gets the added-up Value of the rows that it replaces. `value_of_goods` is not changed,
	because it is the sum of those Values already. Rows are written to the database as they are, because a
	submitted Shipment cannot be saved.
	"""
	# Patches run before migrate syncs the customization files, and this one needs the Items table.
	sync_customizations("easypost_shipping")

	# The meta, not the table: a deleted Custom Field can leave its column behind.
	has_columns = frappe.get_meta("Shipment Delivery Note").has_field("item_code")
	fields = ["name", "parent", "delivery_note", "grand_total", *(OLD_COLUMNS if has_columns else [])]
	rows = frappe.get_all(
		"Shipment Delivery Note",
		filters={"parenttype": "Shipment", "delivery_note": ["is", "set"]},
		fields=fields,
		order_by="parent asc, idx asc",
	)
	by_shipment = {}
	for row in rows:
		by_shipment.setdefault(row.parent, []).append(row)

	has_items = set(frappe.get_all("Shipment Item", filters={"parenttype": "Shipment"}, pluck="parent"))
	for shipment, shipment_rows in by_shipment.items():
		if shipment not in has_items:
			insert_items(shipment, shipment_rows)
		merge_rows(shipment_rows)

	if has_columns:
		for column in OLD_COLUMNS:
			frappe.delete_doc("Custom Field", f"Shipment Delivery Note-{column}", force=True)


def insert_items(shipment: str, rows: list):
	"""A row of the Items table for each old row that has an item, else for each item of its Delivery Note."""
	notes = list(dict.fromkeys(row.delivery_note for row in rows))
	with_item = {note: [r for r in rows if r.delivery_note == note and r.get("item_code")] for note in notes}
	blank = [note for note in notes if not with_item[note]]
	from_note = {}
	for item in get_items(blank):
		from_note.setdefault(item["delivery_note"], []).append(item)

	names = dict(
		frappe.get_all(
			"Item",
			filters={"name": ["in", [r.item_code for note_rows in with_item.values() for r in note_rows]]},
			fields=["name", "item_name"],
			as_list=True,
		)
	)
	items = []
	for note in notes:
		if with_item[note]:
			items += [
				{
					"delivery_note": note,
					**{column: row[column] for column in OLD_COLUMNS},
					"item_name": names.get(row.item_code),
				}
				for row in with_item[note]
			]
		else:
			items += from_note.get(note, [])

	for idx, item in enumerate(items, start=1):
		frappe.get_doc(
			doctype="Shipment Item",
			parent=shipment,
			parenttype="Shipment",
			parentfield="shipment_items",
			idx=idx,
			**item,
		).db_insert()


def merge_rows(rows: list):
	"""Keep the first row of each Delivery Note, with the added-up Value, and number the rows again."""
	by_note = {}
	for row in rows:
		by_note.setdefault(row.delivery_note, []).append(row)

	if all(len(note_rows) == 1 for note_rows in by_note.values()):
		return

	for idx, note_rows in enumerate(by_note.values(), start=1):
		first = note_rows[0]
		frappe.db.set_value(
			"Shipment Delivery Note",
			first.name,
			{"grand_total": sum(flt(row.grand_total) for row in note_rows), "idx": idx},
			update_modified=False,
		)
		for row in note_rows[1:]:
			frappe.db.delete("Shipment Delivery Note", {"name": row.name})
