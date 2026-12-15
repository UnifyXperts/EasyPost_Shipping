// Copyright (c) 2026, UnifyXperts and contributors
// For license information, please see license.txt

frappe.ui.form.on("Delivery Note", {
	setup: function (frm) {
		frm.set_query("customer_shipping_account", () => ({
			filters: { customer: frm.doc.customer, disabled: 0 },
		}));
	},

	// The customer decides who pays, so a new customer brings its own default account.
	customer: function (frm) {
		if (!frm.doc.customer) return;

		frappe
			.xcall(
				"easypost_shipping.easypost_shipping.customer_accounts.get_default_account",
				{
					customer: frm.doc.customer,
				}
			)
			.then((values) => frm.set_value(values));
	},
});
