// Copyright (c) 2026, UnifyXperts and contributors
// For license information, please see license.txt

// Estimate Shipping on a Quotation and on a Sales Order: rates from EasyPost, the Shipping Service, and with
// shipping charges on, the charge in Sales Taxes and Charges. The server side is estimates.py.
const ESTIMATE_METHODS = "easypost_shipping.easypost_shipping.estimates";

const estimate_shipping_handlers = {
	refresh: function (frm) {
		if (frm.is_new() || frm.doc.docstatus === 2) return;

		frm.add_custom_button(__("Estimate Shipping"), () => frm.events.estimate_shipping(frm));
		frm.events.show_estimate_status(frm);
	},

	// An estimate is for the address and the items that it was made for.
	show_estimate_status: function (frm) {
		if (!frm.doc.estimated_shipping_cost) return;

		frappe
			.xcall(`${ESTIMATE_METHODS}.get_estimate_status`, {
				doctype: frm.doctype,
				name: frm.doc.name,
			})
			.then((status) => {
				if (status === "outdated") {
					frm.dashboard.set_headline_alert(
						__(
							"The shipping estimate is out of date. The address or the items changed. Estimate again."
						),
						"orange"
					);
				}
			});
	},

	estimate_shipping: function (frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Estimate Shipping"),
			fields: [
				{
					fieldname: "parcel_template",
					fieldtype: "Link",
					label: __("Parcel Template"),
					options: "Shipment Parcel Template",
					reqd: 1,
					description: __("The box. Its size is used for the estimate."),
				},
				{
					fieldname: "boxes",
					fieldtype: "Int",
					label: __("Boxes"),
					default: 1,
					reqd: 1,
					description: __("The weight of the order is split evenly over the boxes."),
				},
				{ fieldname: "results", fieldtype: "HTML" },
			],
			primary_action_label: __("Get Rates"),
			primary_action(values) {
				frappe
					.xcall(`${ESTIMATE_METHODS}.get_estimate_rates`, {
						doctype: frm.doctype,
						name: frm.doc.name,
						parcel_template: values.parcel_template,
						boxes: values.boxes,
					})
					.then((rates) => frm.events.show_estimate_rates(frm, dialog, rates));
			},
		});
		dialog.show();
	},

	show_estimate_rates: function (frm, dialog, rates) {
		const rows = rates
			.map(
				(rate, idx) => `<tr>
					<td>${frappe.utils.escape_html(rate.carrier)} ${frappe.utils.escape_html(rate.service_name)}
						${rate.is_preferred ? `<span class="indicator-pill green">${__("Preferred")}</span>` : ""}</td>
					<td>${rate.delivery_days ? __("{0} days", [rate.delivery_days]) : ""}</td>
					<td class="text-right">${format_currency(rate.total_price, rate.currency)}</td>
					<td class="text-right"><button class="btn btn-xs btn-primary" data-idx="${idx}">${__(
					"Select"
				)}</button></td>
				</tr>`
			)
			.join("");
		const wrapper = dialog.fields_dict.results.$wrapper;
		wrapper.html(`<p class="text-muted">${__(
			"This is an estimate. The carrier bills by the final weight and size."
		)}</p>
			<table class="table table-bordered"><tbody>${rows}</tbody></table>`);

		wrapper.find("button").on("click", (event) => {
			const rate = rates[$(event.currentTarget).data("idx")];
			frappe
				.xcall(`${ESTIMATE_METHODS}.save_estimate`, {
					doctype: frm.doctype,
					name: frm.doc.name,
					carrier: rate.carrier,
					service_name: rate.service_name,
				})
				.then((saved) => {
					dialog.hide();
					frappe.show_alert({
						message: saved.shipping_service
							? __("Estimate saved. The Shipping Service is {0}.", [
									saved.shipping_service,
							  ])
							: __(
									"Estimate saved. No Parcel Service Type matches this service, so the Shipping Service is not set."
							  ),
						indicator: saved.shipping_service ? "green" : "orange",
					});
					frm.reload_doc().then(() => frm.events.confirm_shipping_charge(frm, rate));
				});
		});
	},

	// With shipping charges on, the user confirms the charge, and it goes on the draft Sales Order.
	confirm_shipping_charge: function (frm, rate) {
		if (rate.shipping_charge == null || frm.doc.docstatus !== 0) return;

		frappe.prompt(
			{
				fieldname: "charge",
				fieldtype: "Currency",
				label: __("Shipping Charge"),
				default: rate.shipping_charge,
				reqd: 1,
				description: __("{0} {1} rate {2}, plus {3}% markup. Change it if needed.", [
					frappe.utils.escape_html(rate.carrier),
					frappe.utils.escape_html(rate.service_name),
					format_currency(rate.total_price, rate.currency),
					rate.shipping_markup,
				]),
			},
			(values) => frm.events.set_shipping_charge(frm, rate, values.charge),
			__("Add the Shipping Charge"),
			__("Add to the {0}", [__(frm.doctype)])
		);
	},

	set_shipping_charge: function (frm, rate, charge) {
		const account = rate.shipping_charge_account;
		const rows = (frm.doc.taxes || []).filter((row) => row.account_head === account);
		const row =
			rows[0] || frm.add_child("taxes", { charge_type: "Actual", account_head: account });
		rows.slice(1).forEach((extra) => frm.get_field("taxes").grid.get_row(extra.name).remove());

		row.charge_type = "Actual";
		row.description = __("Shipping: {0} {1}", [rate.carrier, rate.service_name]);
		frappe.model.set_value(row.doctype, row.name, "tax_amount", charge);
		frm.refresh_field("taxes");
		frm.save();
	},
};

// Each of the two forms loads this file, so the handlers are added once, by the first one.
if (!frappe.estimate_shipping_handlers_added) {
	frappe.estimate_shipping_handlers_added = true;
	frappe.ui.form.on("Quotation", estimate_shipping_handlers);
	frappe.ui.form.on("Sales Order", estimate_shipping_handlers);
}
