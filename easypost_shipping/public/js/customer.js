// Copyright (c) 2026, UnifyXperts and contributors
// For license information, please see license.txt

frappe.ui.form.on("Customer", {
	refresh: function (frm) {
		if (frm.is_new() || !frappe.model.can_read("Customer Shipping Account")) return;

		frm.add_custom_button(
			__("Shipping Accounts"),
			() =>
				frappe.set_route("List", "Customer Shipping Account", { customer: frm.doc.name }),
			__("View")
		);
	},
});
