// Copyright (c) 2026, UnifyXperts and contributors
// For license information, please see license.txt

// Before a Sales Order is submitted, the user checks where it goes and what the label shows.
// The app fills the Shipping Label on save (ship_to.py), and the user changes it in the form.
frappe.provide("easypost_shipping.ship_to");

easypost_shipping.ship_to = {
	// A Cancel stops the submit.
	confirm_before_submit(frm) {
		return new Promise((resolve) => {
			let answered = false;
			frappe.confirm(
				this.summary(frm),
				() => {
					answered = true;
					resolve();
				},
				() => {
					if (answered) return; // the dialog also closes after a Yes
					frappe.validated = false;
					resolve();
				},
				__("Yes, Submit"),
				__("Cancel")
			);
		});
	},

	summary(frm) {
		const doc = frm.doc;
		const place = [doc.ship_to_city, doc.ship_to_state, doc.ship_to_pincode]
			.filter(Boolean)
			.join(" ");
		const rows = [
			[__("Name"), doc.ship_to_name],
			[__("Attention"), doc.ship_to_attention],
			[
				__("Address"),
				[doc.ship_to_address_line1, doc.ship_to_address_line2].filter(Boolean).join(", "),
			],
			[__("City, State, ZIP"), place],
			[__("Country"), doc.ship_to_country],
			[__("Phone"), doc.ship_to_phone],
			[__("Email"), doc.ship_to_email],
			[__("REF"), doc.label_reference],
			[__("PO"), doc.label_po],
			[__("INV"), doc.label_invoice],
			[__("DEPT"), doc.label_department],
			[__("Shipping Service"), doc.shipping_service],
		]
			.filter(([, value]) => value)
			.map(
				([label, value]) =>
					`<tr><td class="text-muted">${label}</td><td>${frappe.utils.escape_html(
						value
					)}</td></tr>`
			)
			.join("");
		const table = rows
			? `<table class="table table-sm">${rows}</table>`
			: `<b>${__("The Shipping Label is empty. Select a Shipping Address and save.")}</b>`;
		return `<b>${__("Check the shipping label before you submit.")}</b>
			<p class="text-muted">${__("It goes to the Delivery Note, the Shipment and the label.")}</p>
			${table}`;
	},
};

// The links that decide the label. The same rules as in ship_to.py: a new Shipping Address fills the whole label
// again, and a new Contact fills the phone and the email again.
const LABEL_LINKS = {
	Quotation: ["shipping_address_name", "contact_person"],
	"Sales Order": ["shipping_address_name", "contact_person"],
	"Delivery Note": ["shipping_address_name", "contact_person"],
	Shipment: ["delivery_address_name", "delivery_contact_name"],
};
const LABEL_FIELDS = [
	"ship_to_name",
	"ship_to_attention",
	"ship_to_address_line1",
	"ship_to_address_line2",
	"ship_to_city",
	"ship_to_state",
	"ship_to_pincode",
	"ship_to_country",
	"ship_to_phone",
	"ship_to_email",
];
const FORM_FIELDS = [
	"shipping_address_name",
	"contact_person",
	"customer_name",
	"custom_shipping_phone",
	"delivery_address_name",
	"delivery_contact_name",
	"delivery_customer",
	"custom_delivery_customer_name",
];

easypost_shipping.ship_to.fill_label = function (frm, fields) {
	if (frm.doc.docstatus !== 0) return;

	const values = Object.fromEntries(
		FORM_FIELDS.filter((field) => frm.doc[field] != null).map((field) => [
			field,
			frm.doc[field],
		])
	);
	frappe
		.xcall("easypost_shipping.easypost_shipping.ship_to.get_form_label", {
			doctype: frm.doctype,
			values,
		})
		.then((label) => {
			const changed = Object.fromEntries(
				fields
					.filter(
						(field) =>
							field in label && (frm.doc[field] || "") !== (label[field] || "")
					)
					.map((field) => [field, label[field] || ""])
			);
			if (Object.keys(changed).length) frm.set_value(changed);
		});
};

// Each form of the app loads this file, so the handlers are added once, by the first one.
if (!easypost_shipping.ship_to_handlers_added) {
	easypost_shipping.ship_to_handlers_added = true;

	frappe.ui.form.on("Sales Order", {
		before_submit(frm) {
			return easypost_shipping.ship_to.confirm_before_submit(frm);
		},
	});

	for (const [doctype, [address_field, contact_field]] of Object.entries(LABEL_LINKS)) {
		frappe.ui.form.on(doctype, {
			[address_field](frm) {
				if (frm.doc[address_field])
					easypost_shipping.ship_to.fill_label(frm, LABEL_FIELDS);
			},
			[contact_field](frm) {
				if (frm.doc[contact_field]) {
					easypost_shipping.ship_to.fill_label(frm, [
						"ship_to_phone",
						"ship_to_email",
					]);
				}
			},
		});
	}
}
