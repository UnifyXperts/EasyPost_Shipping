// Copyright (c) 2026, UnifyXperts and contributors
// For license information, please see license.txt

// ERPNext colors only Booked in this list. Every other status falls back to the document status,
// so a Completed Shipment showed as Submitted. Frappe runs this file after the ERPNext list script.
const erpnext_list_settings = frappe.listview_settings["Shipment"] || {};

frappe.listview_settings["Shipment"] = {
	...erpnext_list_settings,
	add_fields: [...new Set([...(erpnext_list_settings.add_fields || []), "status"])],
	get_indicator: function (doc) {
		if (doc.tracking_email_status == "Failed") {
			return [__("Email Failed"), "red", "tracking_email_status,=,Failed"];
		}
		if (doc.status == "Completed") {
			return [__("Completed"), "green", "status,=,Completed"];
		}
		return erpnext_list_settings.get_indicator?.(doc);
	},
};
