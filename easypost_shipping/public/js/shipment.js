// Copyright (c) 2026, UnifyXperts and contributors
// For license information, please see license.txt

const EASYPOST_PROVIDER = "EasyPost";
const SHIPPING_METHODS = "easypost_shipping.easypost_shipping.shipping";
const SALES_ORDER_METHODS = "easypost_shipping.easypost_shipping.sales_orders";
const CUSTOMS_METHODS = "easypost_shipping.easypost_shipping.customs";
const SHIPMENT_ITEM_METHODS = "easypost_shipping.easypost_shipping.shipment_items";
const ACCOUNT_METHODS = "easypost_shipping.easypost_shipping.customer_accounts";
const PICKUP_METHODS = "easypost_shipping.easypost_shipping.pickup_contacts";
const REFUND_METHOD = "easypost_shipping.easypost_shipping.refunds.refund_label";
const OUTSIDE_LABEL_METHOD =
	"easypost_shipping.easypost_shipping.outside_labels.record_outside_label";
// How the notice about who pays is colored, for each mode of customer_accounts.py.
const CUSTOMER_ACCOUNT = "Customer Account";
const BILLING_COLORS = { customer: "blue", blocked: "red", confirm: "orange" };
// After these Tracking Statuses the parcels do not move. Keep the list as FINAL_STATUSES in tracking_statuses.py.
const FINAL_STATUSES = ["Delivered", "Return to Sender", "Cancelled"];

frappe.ui.form.on("Shipment", {
	setup: function (frm) {
		frm.set_query("customer_shipping_account", () => ({
			filters: { customer: frm.doc.delivery_customer, disabled: 0 },
		}));
	},

	onload: function (frm) {
		if (frm.is_new()) {
			frm.events.load_default_pickup_contact(frm);
		}
	},

	// ERPNext sets the pickup contact to the logged-in user when the pickup company is set, and
	// Create > Shipment does the same. This runs after it, and sets the Default Pickup Contact.
	pickup_contact_person: function (frm) {
		frm.events.use_default_pickup_contact(frm);
	},

	load_default_pickup_contact: function (frm) {
		frappe.xcall(`${PICKUP_METHODS}.get_default_pickup_contact`).then((contact) => {
			frm.default_pickup_contact = contact;
			frm.events.use_default_pickup_contact(frm);
		});
	},

	use_default_pickup_contact: function (frm) {
		const contact = frm.default_pickup_contact;
		const person = frm.doc.pickup_contact_person;
		if (!contact || !frm.is_new() || frm.doc.pickup_from_type !== "Company") return;

		// Only the empty value and the logged-in user, which ERPNext fills in, are replaced.
		if ((!person || person === frappe.session.user) && person !== contact) {
			frm.set_value("pickup_contact_person", contact);
		}
	},

	refresh: function (frm) {
		if (frm.doc.docstatus === 2) {
			frm.events.show_cancelled_label(frm);
		}

		frm.events.show_tracking_email(frm);
		frm.events.set_customs_requirements(frm);

		if (frm.doc.docstatus === 0) {
			// A Shipment made with Create > Shipment is not saved yet, so it has no Sales Order. A saved one
			// keeps the Sales Order that the user chose, until the Delivery Notes change.
			if (frm.is_new() || !frm.doc.custom_sales_order) frm.events.set_sales_order(frm);
			frm.events.set_items(frm);
		}

		if (frm.doc.docstatus === 0 && frm.doc.shipment_delivery_note.length) {
			frm.add_custom_button(__("Get Parcels"), () => frm.events.get_parcels(frm));
		}

		if (frm.doc.docstatus === 1 && !frm.doc.shipment_id) {
			frm.events.add_booking_buttons(frm);
		}

		if (frm.doc.shipment_id && frm.doc.service_provider === EASYPOST_PROVIDER) {
			// A tracker id (trk_) is a label that was made outside ERPNext. EasyPost has no label for it.
			if (!frm.doc.shipment_id.startsWith("trk_")) {
				frm.add_custom_button(
					__("Print Shipping Label"),
					() => frm.events.print_shipping_label(frm),
					__("Tools")
				);
			}

			if (!FINAL_STATUSES.includes(frm.doc.tracking_status)) {
				frm.add_custom_button(
					__("Update Tracking"),
					() => frm.events.update_tracking(frm),
					__("Tools")
				);
				frm.add_custom_button(
					__("Track Status"),
					() => frm.events.track_status(frm),
					__("View")
				);
			}
		}
	},

	// The customs form of a route to another country or to a US military address uses the Description of
	// Content, so it is required there. The server makes the same check on save (customs.check_customs_details).
	set_customs_requirements: function (frm) {
		if (frm.doc.docstatus !== 0) return;

		const set_required = (needed, from_us) => {
			frm.set_df_property("customs_contents_type", "hidden", needed ? 0 : 1);
			frm.set_df_property("customs_contents_type", "reqd", needed ? 1 : 0);
			frm.set_df_property("customs_export_filing", "hidden", needed ? 0 : 1);
			// The EEL or PFC is for goods that leave the US.
			frm.set_df_property("customs_export_filing", "reqd", needed && from_us ? 1 : 0);
			frm.set_df_property("description_of_content", "reqd", needed ? 1 : 0);
			frm.set_df_property(
				"description_of_content",
				"description",
				needed
					? __("The customs form uses this text as the description of each item.")
					: ""
			);
		};
		if (!frm.doc.delivery_address_name) return set_required(false);

		const get_address = (name, fields) =>
			name ? frappe.db.get_value("Address", name, fields) : Promise.resolve({ message: {} });
		Promise.all([
			frappe.xcall(`${CUSTOMS_METHODS}.customs_settings`),
			get_address(frm.doc.delivery_address_name, ["state", "city", "country"]),
			get_address(frm.doc.pickup_address_name, ["country"]),
		]).then(([enabled, delivery, pickup]) => {
			const to = delivery.message || {};
			const state = (frm.doc.ship_to_state || to.state || "").trim().toUpperCase();
			const city = (frm.doc.ship_to_city || to.city || "").trim().toUpperCase();
			const to_country = frm.doc.ship_to_country || to.country;
			const from_country = (pickup.message || {}).country;
			const military =
				["AA", "AE", "AP"].includes(state) ||
				state.startsWith("ARMED FORCES") ||
				["APO", "FPO", "DPO"].includes(city);
			const international = Boolean(
				to_country && from_country && to_country !== from_country
			);
			set_required(
				military ? enabled.military : international ? enabled.international : false,
				military || from_country === "United States"
			);
		});
	},

	delivery_address_name: function (frm) {
		frm.events.set_customs_requirements(frm);
	},

	pickup_address_name: function (frm) {
		frm.events.set_customs_requirements(frm);
	},

	ship_to_country: function (frm) {
		frm.events.set_customs_requirements(frm);
	},

	ship_to_state: function (frm) {
		frm.events.set_customs_requirements(frm);
	},

	ship_to_city: function (frm) {
		frm.events.set_customs_requirements(frm);
	},

	// The Sales Order of the Delivery Notes, with its Customer PO.
	set_sales_order: function (frm) {
		const delivery_notes = frm.doc.shipment_delivery_note
			.map((row) => row.delivery_note)
			.filter(Boolean);
		if (!delivery_notes.length) return;

		frappe
			.xcall(`${SALES_ORDER_METHODS}.get_sales_order_details`, { delivery_notes })
			.then((details) => {
				// No answer means the user cannot read every Delivery Note. The server sets the fields on save.
				if (details == null) return;

				frm.events.show_sales_order(frm, details.sales_order, details);
			});
	},

	// Compare first, or every refresh would mark a saved draft as edited.
	show_sales_order: function (frm, sales_order, details) {
		// The Customer PO can be typed. It follows the Sales Order only when that changes, or when it is empty.
		const order_changed = (frm.doc.custom_sales_order || null) !== (sales_order || null);
		const values = {
			custom_sales_order: sales_order || null,
		};
		if (order_changed || !frm.doc.custom_customer_po) {
			values.custom_customer_po = details.customer_po || null;
		}
		const changed = Object.entries(values).filter(
			([field, value]) => (frm.doc[field] || null) !== value
		);
		if (changed.length) frm.set_value(Object.fromEntries(changed));
	},

	// The user selected another Sales Order: its Customer PO replaces the old one.
	custom_sales_order: function (frm) {
		frappe
			.xcall(`${SALES_ORDER_METHODS}.get_form_details`, {
				sales_order: frm.doc.custom_sales_order,
			})
			.then((details) =>
				frm.events.show_sales_order(frm, frm.doc.custom_sales_order, details)
			);
	},

	set_items: function (frm) {
		const delivery_notes = frm.doc.shipment_delivery_note
			.map((row) => row.delivery_note)
			.filter(Boolean);

		frappe
			.xcall(`${SHIPMENT_ITEM_METHODS}.get_form_items`, { delivery_notes })
			.then((items) => {
				// No answer means the user cannot read every Delivery Note. The server fills the table on save.
				if (items == null) return;

				// Compare first, or every refresh would mark a saved draft as edited.
				const fields = [
					"delivery_note",
					"item_code",
					"item_name",
					"qty",
					"uom",
					"total_weight",
					"weight_uom",
				];
				const shown = (frm.doc.shipment_items || []).map((row) =>
					fields.map((field) => row[field] ?? null)
				);
				const fresh = items.map((item) => fields.map((field) => item[field] ?? null));
				if (JSON.stringify(shown) === JSON.stringify(fresh)) return;

				frm.clear_table("shipment_items");
				items.forEach((item) => frm.add_child("shipment_items", item));
				frm.refresh_field("shipment_items");
			});
	},

	shipment_delivery_note_remove: function (frm) {
		frm.events.set_sales_order(frm);
		frm.events.set_items(frm);
	},

	// Cancelling does not refund the label. The cancelled Shipment says so, and has the button to ask for it.
	show_cancelled_label: function (frm) {
		if (!frm.doc.shipment_id || frm.doc.service_provider !== EASYPOST_PROVIDER) return;

		if (frm.doc.shipment_id.startsWith("trk_")) {
			frm.set_intro(
				__("The label was made elsewhere. Cancel it on the carrier site."),
				"orange"
			);
		} else if (frm.doc.refund_status) {
			const color = frm.doc.refund_status === "Rejected" ? "red" : "blue";
			frm.set_intro(__("Label refund: {0}.", [__(frm.doc.refund_status)]), color);
		} else {
			frm.set_intro(
				__(
					"The label {0} is still bought. If the parcel was not scanned, ask EasyPost for a refund.",
					[frappe.utils.escape_html(frm.doc.awb_number || frm.doc.shipment_id)]
				),
				"orange"
			);
			frm.add_custom_button(__("Refund Label"), () => frm.events.refund_label(frm)).addClass(
				"btn-primary"
			);
		}
	},

	refund_label: function (frm) {
		frappe.confirm(
			__(
				"Ask EasyPost to refund the label? Do this only if the carrier has not scanned the parcel."
			),
			() =>
				frappe.xcall(REFUND_METHOD, { shipment: frm.doc.name }).then((status) => {
					frm.reload_doc();
					frappe.show_alert({
						message: __("Label refund: {0}.", [__(status)]),
						indicator: status === "Rejected" ? "red" : "green",
					});
				})
		);
	},

	add_booking_buttons: function (frm) {
		frm.company_billing_message = null;
		if (frm.doc.bill_shipping_to !== CUSTOMER_ACCOUNT) {
			frm.billing_mode = "company";
			frm.events.add_label_buttons(frm);
			frm.events.add_outside_label_button(frm);
			return;
		}

		// The customer pays, so ask the server what the app may do before it shows the buttons.
		frappe
			.xcall(`${ACCOUNT_METHODS}.get_billing_status`, { shipment: frm.doc.name })
			.then((billing) => {
				frm.billing_mode = billing.mode;
				frm.set_intro(
					frappe.utils.escape_html(billing.message),
					BILLING_COLORS[billing.mode]
				);
				if (billing.mode === "confirm") {
					frm.company_billing_message = billing.message;
				}
				if (billing.mode !== "blocked") {
					frm.events.add_label_buttons(frm);
				}
				frm.events.add_outside_label_button(frm);
			});
	},

	add_label_buttons: function (frm) {
		if (frm.doc.shipping_service) {
			frm.add_custom_button(__("Buy Label"), () =>
				frm.events.buy_locked_service(frm)
			).addClass("btn-primary");
			frm.add_custom_button(
				__("Compare Rates"),
				() => frm.events.confirm_fetch_rates(frm),
				__("Tools")
			);
		} else {
			frm.add_custom_button(__("Compare Rates"), () => frm.events.confirm_fetch_rates(frm));
		}
	},

	show_tracking_email: function (frm) {
		if (frm.doc.docstatus !== 1 || !frm.doc.awb_number) return;

		if (frm.doc.tracking_email_status === "Failed") {
			frm.dashboard.set_headline_alert(
				__("The tracking email was not sent. {0}", [
					frappe.utils.escape_html(frm.doc.tracking_email_note || ""),
				]) +
					(frm.doc.tracking_email_tries
						? " " + __("Tries: {0}.", [frm.doc.tracking_email_tries])
						: ""),
				"red"
			);
		}
		frm.add_custom_button(
			__("Send Tracking Email"),
			() =>
				frappe.call({
					method: "easypost_shipping.easypost_shipping.tracking_emails.send_tracking_email_now",
					args: { shipment: frm.doc.name },
					freeze: true,
					callback(r) {
						frappe.show_alert({
							message: __("Tracking email: {0}", [__(r.message)]),
							indicator: { Sent: "green", Skipped: "orange", Failed: "red" }[
								r.message
							],
						});
						frm.reload_doc();
					},
				}),
			__("Tools")
		);
	},

	add_outside_label_button: function (frm) {
		frm.add_custom_button(
			__("Add Label Made Elsewhere"),
			() => frm.events.add_outside_label(frm),
			__("Tools")
		);
	},

	add_outside_label: function (frm) {
		frappe.prompt(
			[
				{
					fieldname: "carrier",
					fieldtype: "Link",
					label: __("Carrier"),
					options: "Parcel Service",
					reqd: 1,
				},
				{
					fieldname: "tracking_number",
					fieldtype: "Data",
					label: __("Tracking Number"),
					reqd: 1,
				},
			],
			(values) =>
				frappe
					.xcall(OUTSIDE_LABEL_METHOD, { shipment: frm.doc.name, ...values })
					.then(() => {
						frm.reload_doc();
						frappe.show_alert({
							message: __("EasyPost tracks the label now."),
							indicator: "green",
						});
					}),
			__("Label Made Elsewhere"),
			__("Add Label")
		);
	},

	// Resolves when the label may be bought. For a customer who pays, but whom the app cannot bill,
	// the user must first confirm a label on the company account (the Warn setting).
	confirm_company_billing: function (frm) {
		if (!frm.company_billing_message) {
			return Promise.resolve();
		}
		return new Promise((resolve) =>
			frappe.confirm(
				`${frappe.utils.escape_html(frm.company_billing_message)}<br><br>${__(
					"Buy this label on your account?"
				)}`,
				() => {
					frm.company_billing_confirmed = true;
					resolve();
				}
			)
		);
	},

	get_parcels: function (frm) {
		const fill = () =>
			frappe.call({
				method: "easypost_shipping.easypost_shipping.parcels.get_parcels",
				args: {
					delivery_notes: frm.doc.shipment_delivery_note.map((row) => row.delivery_note),
					parcel_template: frm.doc.parcel_template || null,
				},
				callback: (r) => {
					frm.clear_table("shipment_parcel");
					(r.message || []).forEach((row) => frm.add_child("shipment_parcel", row));
					frm.refresh_field("shipment_parcel");
					// A Parcel Template gives the box size. Without one, the user enters it.
					if (!frm.doc.parcel_template) {
						frappe.show_alert(
							__("Enter the box length, width and height for each parcel.")
						);
					}
				},
			});

		if (!frm.doc.shipment_parcel.length) return fill();
		frappe.confirm(__("Replace the current parcel rows?"), fill);
	},

	buy_locked_service: function (frm) {
		frm.events.confirm_company_billing(frm).then(() => frm.events.fetch_locked_rate(frm));
	},

	fetch_locked_rate: function (frm) {
		frappe.call({
			method: `${SHIPPING_METHODS}.fetch_shipping_rates`,
			freeze: true,
			freeze_message: __("Getting the rate"),
			args: { shipment: frm.doc.name, locked: 1 },
			callback: function (r) {
				const rate = (r.message || [])[0];
				if (!rate) return;
				const days = rate.delivery_days
					? __(", about {0} days", [rate.delivery_days])
					: "";
				frappe.confirm(
					__("Buy {0} {1} for {2}{3}?", [
						frappe.utils.escape_html(rate.carrier),
						frappe.utils.escape_html(rate.service_name),
						format_currency(rate.total_price, rate.currency, 2),
						days,
					]),
					() => create_shipment(frm, rate)
				);
			},
		});
	},

	confirm_fetch_rates: function (frm) {
		frm.events.confirm_company_billing(frm).then(() => frm.events.confirm_parcels(frm));
	},

	confirm_parcels: function (frm) {
		if (frm.doc.shipment_parcel.length <= 1) {
			frm.events.fetch_shipping_rates(frm);
			return;
		}

		frappe.confirm(
			__(
				"The parcels have different weights, so the carrier can charge more than the rate shown. Compare rates?"
			),
			() => frm.events.fetch_shipping_rates(frm)
		);
	},

	fetch_shipping_rates: function (frm) {
		frappe.call({
			method: `${SHIPPING_METHODS}.fetch_shipping_rates`,
			freeze: true,
			freeze_message: __("Comparing Rates"),
			args: { shipment: frm.doc.name },
			callback: function (r) {
				if (r.message && r.message.length) {
					select_from_available_services(frm, r.message);
				} else {
					frappe.msgprint({
						message: __("EasyPost returned no rates for this Shipment."),
						title: __("No Rates"),
					});
				}
			},
		});
	},

	print_shipping_label: function (frm) {
		frappe.call({
			method: `${SHIPPING_METHODS}.print_shipping_label`,
			freeze: true,
			freeze_message: __("Printing Shipping Label"),
			args: { shipment: frm.doc.name },
			callback: function (r) {
				const urls = r.message || [];
				// PNG labels print as one PDF, a page per parcel. Older labels were bought as PDFs.
				if (urls.length && urls.every(is_png)) {
					const path =
						"/api/method/easypost_shipping.easypost_shipping.labels.download_shipping_label";
					window.open(`${path}?shipment=${encodeURIComponent(frm.doc.name)}`);
					return;
				}
				open_links(urls, __("Shipping Labels"), __("Label"));
			},
		});
	},

	update_tracking: function (frm) {
		frappe.call({
			method: `${SHIPPING_METHODS}.update_tracking`,
			freeze: true,
			freeze_message: __("Updating Tracking"),
			args: { shipment: frm.doc.name },
			callback: function (r) {
				if (!r.exc) {
					frm.reload_doc();
				}
			},
		});
	},

	track_status: function (frm) {
		if (!frm.doc.tracking_url) {
			frappe.msgprint({
				message: __(
					"Shipment {0} on {1} has no tracking page yet. Click Update Tracking.",
					[
						frappe.utils.escape_html(frm.doc.shipment_id),
						frappe.utils.escape_html(frm.doc.service_provider),
					]
				),
				title: __("No Tracking Page"),
			});
			return;
		}

		open_links(frm.doc.tracking_url.split(", "), __("Tracking Pages"), __("Tracking"));
	},
});

function is_png(url) {
	try {
		return new URL(url).pathname.toLowerCase().endsWith(".png");
	} catch (error) {
		return false;
	}
}

// Browsers block every popup after the first, so more than one link goes into a dialog.
function open_links(urls, title, label) {
	if (!urls.length) {
		return;
	}
	if (urls.length === 1) {
		window.open(urls[0]);
		return;
	}

	const items = urls.map((url, index) => {
		const href = frappe.utils.escape_html(url);
		const text = __("{0} for Parcel {1}", [label, index + 1]);
		return `<li><a href="${href}" target="_blank" rel="noopener noreferrer">${text}</a></li>`;
	});
	frappe.msgprint({ title: title, message: `<ul class="list-unstyled">${items.join("")}</ul>` });
}

function select_from_available_services(frm, available_services) {
	frappe.require("easypost_shipping.bundle.js", () =>
		show_service_selector(frm, available_services)
	);
}

function show_service_selector(frm, available_services) {
	// Preferred services first. The server already sorts each group by price.
	const services = [];
	for (const service of available_services) {
		if (service.is_preferred) {
			services.push(service);
		}
	}
	for (const service of available_services) {
		if (!service.is_preferred) {
			services.push(service);
		}
	}

	const dialog = new frappe.ui.Dialog({
		title: __("Select Service to Create Shipment"),
		size: "large",
		fields: [{ fieldtype: "HTML", fieldname: "available_services" }],
	});

	dialog.fields_dict.available_services.$wrapper.html(
		frappe.render_template("easypost_service_selector", {
			services: services,
			billed_to_customer: frm.billing_mode === "customer",
		})
	);

	dialog.$body.on("click", "[data-service-index]", function () {
		const service = services[cint($(this).attr("data-service-index"))];
		dialog.hide();
		if (frm.doc.shipping_service && !is_locked_service(frm, service)) {
			frappe.confirm(
				__("This is not the Shipping Service {0} set on the order. Buy it anyway?", [
					frappe.utils.escape_html(frm.doc.shipping_service),
				]),
				() => create_shipment(frm, service)
			);
			return;
		}
		create_shipment(frm, service);
	});

	dialog.show();
}

// The server marks the services of the Shipping Service on the order, with its aliases. FedEx Ground also
// accepts Home Delivery.
function is_locked_service(frm, service) {
	return Boolean(service.is_locked);
}

function create_shipment(frm, service) {
	frappe.call({
		method: `${SHIPPING_METHODS}.create_shipment`,
		freeze: true,
		freeze_message: __("Creating Shipment"),
		args: {
			shipment: frm.doc.name,
			order_id: service.order_id,
			carrier: service.carrier,
			service_name: service.service_name,
			confirm_company_billing: frm.company_billing_confirmed ? 1 : 0,
		},
		callback: function (r) {
			if (!r.exc) {
				frm.reload_doc();
				frappe.msgprint({
					message: __("{0} booked Shipment {1}.", [
						frappe.utils.escape_html(r.message.service_provider),
						`<b>${frappe.utils.escape_html(r.message.shipment_id)}</b>`,
					]),
					title: __("Shipment Booked"),
					indicator: "green",
				});
				frm.events.update_tracking(frm);
			}
		},
	});
}

frappe.ui.form.on("Shipment Delivery Note", {
	delivery_note: function (frm) {
		frm.events.set_sales_order(frm);
		frm.events.set_items(frm);
	},
});
