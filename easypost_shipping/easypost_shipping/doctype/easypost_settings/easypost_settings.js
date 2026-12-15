// Copyright (c) 2026, UnifyXperts and contributors
// For license information, please see license.txt

frappe.ui.form.on("EasyPost Settings", {
	refresh(frm) {
		frm.events.show_status(frm);
		if (!frm.doc.enabled) return;
		frm.add_custom_button(__("Sync Carrier Accounts"), () =>
			frm.call({
				doc: frm.doc,
				method: "sync_carrier_accounts",
				freeze: true,
				freeze_message: __("Reading carrier accounts from EasyPost"),
				callback: (r) => {
					if (r.exc) return;
					frm.reload_doc();
					frappe.show_alert({
						message: __("{0} carrier accounts synced", [r.message]),
						indicator: "green",
					});
				},
			})
		);
	},

	// One line at the top of every tab that says what the settings do now.
	show_status(frm) {
		if (!frm.doc.enabled) {
			frm.set_intro(
				__("EasyPost is off. Tick Enabled on the Connection tab to use it."),
				"yellow"
			);
		} else if (frm.doc.use_test_environment) {
			frm.set_intro(
				__("Test environment. Labels are not real, and no email is sent."),
				"orange"
			);
		} else {
			frm.set_intro(
				__("Production. Labels are real and you are charged for them."),
				"green"
			);
		}
	},
});
