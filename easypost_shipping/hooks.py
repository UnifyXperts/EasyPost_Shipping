app_name = "easypost_shipping"
app_title = "EasyPost Shipping"
app_publisher = "UnifyXperts"
app_description = "Compare carrier rates, buy labels and track parcels from ERPNext, with EasyPost"
app_email = "support@unifyxperts.com"
app_license = "gpl-3.0"
app_logo_url = "/assets/easypost_shipping/images/logo.svg"

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		"route": "/desk/easypost-settings",
		"has_permission": "easypost_shipping.permissions.can_open_app",
	}
]

required_apps = ["erpnext"]

app_include_icons = ["/assets/easypost_shipping/icons.svg"]

doctype_js = {
	"Shipment": ["public/js/shipment.js", "public/js/ship_to.js"],
	"Sales Order": ["public/js/sales_order.js", "public/js/ship_to.js", "public/js/estimate_shipping.js"],
	"Delivery Note": ["public/js/delivery_note.js", "public/js/ship_to.js"],
	"Quotation": ["public/js/ship_to.js", "public/js/estimate_shipping.js"],
	"Customer": "public/js/customer.js",
}
doctype_list_js = {"Shipment": "public/js/shipment_list.js"}

after_install = "easypost_shipping.install.after_install"
after_migrate = "easypost_shipping.install.after_migrate"
before_tests = "easypost_shipping.tests.bootstrap.before_tests"

scheduler_events = {
	"cron": {"*/10 * * * *": ["easypost_shipping.easypost_shipping.tracking_emails.send_due_emails"]},
	"daily_long": [
		"easypost_shipping.easypost_shipping.shipping.update_tracking_info_daily",
		"easypost_shipping.easypost_shipping.refunds.update_refund_statuses",
	],
}

doc_events = {
	"Quotation": {
		"validate": "easypost_shipping.easypost_shipping.ship_to.fill_ship_to",
	},
	"Sales Invoice": {
		"before_validate": "easypost_shipping.easypost_shipping.shipping_charges.split_shipping",
		"validate": "easypost_shipping.easypost_shipping.ship_to.fill_ship_to",
		"on_update_after_submit": "easypost_shipping.easypost_shipping.ship_to.warn_about_tax",
	},
	"Shipment": {
		"before_cancel": "easypost_shipping.easypost_shipping.cancellations.before_cancel",
		"on_cancel": "easypost_shipping.easypost_shipping.cancellations.on_cancel",
		"validate": [
			"easypost_shipping.easypost_shipping.sales_orders.set_sales_order",
			"easypost_shipping.easypost_shipping.shipment_items.set_items",
			"easypost_shipping.easypost_shipping.ship_to.fill_ship_to",
			"easypost_shipping.easypost_shipping.customs.check_customs_details",
			"easypost_shipping.easypost_shipping.pickup_contacts.set_default_pickup_contact",
			"easypost_shipping.easypost_shipping.delivery_phones.set_delivery_phone",
			"easypost_shipping.easypost_shipping.tracking_emails.set_email_address",
			"easypost_shipping.easypost_shipping.customer_accounts.validate_customer_account",
			"easypost_shipping.easypost_shipping.utils.validate_tracking_status",
			"easypost_shipping.easypost_shipping.utils.validate_shipment",
		],
	},
	"Sales Order": {
		"validate": [
			"easypost_shipping.easypost_shipping.customer_accounts.validate_customer_account",
			"easypost_shipping.easypost_shipping.ship_to.fill_ship_to",
		],
		"on_update_after_submit": "easypost_shipping.easypost_shipping.ship_to.warn_about_tax",
	},
	"Delivery Note": {
		"before_validate": "easypost_shipping.easypost_shipping.shipping_charges.split_shipping",
		"validate": [
			"easypost_shipping.easypost_shipping.customer_accounts.validate_customer_account",
			"easypost_shipping.easypost_shipping.ship_to.fill_ship_to",
		],
	},
}

# Log Settings deletes EasyPost Log rows after this many days. Change it in Log Settings.
default_log_clearing_doctypes = {"EasyPost Log": 30}
