<img src="./easypost_shipping/public/images/logo.svg" alt="EasyPost Shipping logo" width="64" align="left"/>

# EasyPost Shipping

**Carrier rates, labels and tracking for the ERPNext Shipment, through EasyPost.** A Frappe app for ERPNext v16 by UnifyXperts.

[![CI](https://github.com/UnifyXperts/EasyPost_Shipping/actions/workflows/ci.yml/badge.svg?branch=version-16&event=push)](https://github.com/UnifyXperts/EasyPost_Shipping/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/UnifyXperts/EasyPost_Shipping)](https://github.com/UnifyXperts/EasyPost_Shipping/releases)
[![License: GPL v3](https://img.shields.io/badge/License-GPL_v3-blue.svg)](license.txt)

[User guide](https://github.com/UnifyXperts/EasyPost_Shipping/wiki) · [Install](#install) · [Releases](https://github.com/UnifyXperts/EasyPost_Shipping/releases) · [Report a problem](https://github.com/UnifyXperts/EasyPost_Shipping/issues/new/choose)

---

## From Delivery Note to doorstep

1. Make a **Shipment** from a Delivery Note. **Get Parcels** fills the parcels from the Packing Slips, or from the item weights.
2. Submit it, and click **Fetch Shipping Rates**. The rates of all your EasyPost carrier accounts show in one table.
3. Select a rate. The app buys the label, and writes the carrier and the tracking number to the Delivery Notes.
4. Click **Print Shipping Label**. You get one PDF, with a page of your label size for each parcel.
5. The tracking updates every day, or within a minute with the webhook. When every parcel is delivered, the Shipment is **Completed**.

One EasyPost order holds all the parcels of a Shipment, so a multi-parcel Shipment is bought as one.

## Next to erpnext-shipping

The app works like Frappe's [erpnext-shipping](https://github.com/frappe/erpnext-shipping), with EasyPost as the only provider. It keeps the same Shipment flow and the same Parcel Service catalog, and adds:

| Area | What this app adds |
| --- | --- |
| Labels | A label size (4x6, 4x8 or 8.5x11), one PDF for all parcels, refunds, and labels made elsewhere that the app tracks |
| Tracking | The EasyPost tracker statuses, a signed tracking webhook, the Completed status, and tracking emails to the customer |
| Orders | A shipping estimate on the Quotation and the Sales Order, and an editable Shipping Label section from the Quotation to the Shipment |
| Billing | Customer shipping accounts, and shipping charges with a markup |
| Safety | The server checks permissions and reads each value from the saved document, refuses rates that are out of date, and logs each API call without account numbers |

Use one of the two apps on a site. This app replaces the Tracking Status options of every Shipment with the EasyPost statuses, which `erpnext-shipping` does not know.

## Options

Each option is in **EasyPost Settings**, and it is off until you turn it on.

| Option | What it does |
| --- | --- |
| Tracking Webhook | EasyPost sends each tracking change within a minute. The app checks the HMAC signature of each call. |
| Default Pickup Contact | Fills the pickup contact of a new Shipment. |
| Send Tracking Emails | Once a day, emails each customer the tracking of their Shipments, with an Email Template that you choose. |
| Bill Customer Shipping Accounts | Bills a label to the carrier account of the customer. Without an account, the label is blocked, or the user confirms. |
| Military Shipping | Ships to APO, FPO and DPO addresses, with a customs form. |
| Ship to Other Countries | Ships to addresses in other countries, with a customs form. Each item carries the Customs Tariff Number and the Country of Origin of its Item. |
| Add Shipping Charges | Adds the rate plus a markup to the Sales Order as a charge. The invoices share it by weight or by value, or the first invoice takes it all. |

## Limits

- **One description for each Shipment:** the customs form describes every item with the Description of Content of the Shipment. An estimate on a Quotation or a Sales Order uses the Item Name of each item.
- **Duties and taxes:** the rates are for the transport only. The app does not quote the duties or the taxes of the destination country.
- **Restricted goods:** the customs form declares no restriction. For goods that need a license, a permit or an inspection, book the label on the carrier site. Then click **Tools > Add Label Made Elsewhere** on the Shipment, and the app tracks the parcel.

## Requirements

- Frappe Framework and ERPNext v16.
- An [EasyPost](https://www.easypost.com) account, with the carrier accounts that you use.
- The scheduler on, for the daily tracking, refunds and emails.

## Install

```bash
bench get-app https://github.com/UnifyXperts/EasyPost_Shipping --branch version-16
bench --site your-site install-app easypost_shipping
```

## First setup

1. Open **EasyPost Settings**. The app tile on the apps screen opens it.
2. Enter the **Test API Key** and the **Production API Key**, tick **Use Test Environment** and **Enabled**, and save. The app checks the key.
3. Click **Sync Carrier Accounts**, and clear **Enabled** on each account that must not be rated.
4. Set the parcel units and the **Label Size**.
5. Buy a test label on a Shipment. Then clear **Use Test Environment** for real labels.

## Background jobs

| Job | When | What it does |
| --- | --- | --- |
| Update tracking | Daily | Reads the tracking of each open Shipment from EasyPost |
| Update refunds | Daily | Reads the status of each refund that EasyPost has not finished |
| Tracking emails | Every 10 minutes | Sends the emails at the time that you set, once a day |

## Troubleshooting

| Problem | Fix |
| --- | --- |
| Invalid EasyPost API Key | The key does not match the environment. Check **Use Test Environment**. |
| EasyPost returned no rates | Click **Sync Carrier Accounts**, and check that an account is enabled for the route. |
| Pickup phone is required | Enter a phone that starts with `+` on the pickup Address, or on the pickup contact. |
| The webhook calls are refused | Enter the same secret in EasyPost and in **Webhook Secret**. |

Each API call is in the **EasyPost Log**, with its request, response and status.

## For app developers

An app that emails its own customers, such as a store integration, can stop the tracking email of a Shipment. Add a function to the `easypost_skip_tracking_email` hook. It takes the Shipment, and returns the reason to skip it, or `None`:

```python
# hooks.py of your app
easypost_skip_tracking_email = ["your_app.shipping.skip_tracking_email"]
```

## User guide

- [EasyPost Settings](https://github.com/UnifyXperts/EasyPost_Shipping/wiki/EasyPost-Settings)
- [Quotation and Sales Order](https://github.com/UnifyXperts/EasyPost_Shipping/wiki/Quotation-and-Sales-Order)
- [Shipment](https://github.com/UnifyXperts/EasyPost_Shipping/wiki/Shipment)
- [Customer Shipping Accounts](https://github.com/UnifyXperts/EasyPost_Shipping/wiki/Customer-Shipping-Accounts)

## Develop

```bash
cd apps/easypost_shipping
pre-commit install
bench --site your-site set-config allow_tests true
bench --site your-site run-tests --app easypost_shipping
```

The tests make their own company, and they mock every EasyPost call, so they need no API key. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[GNU General Public License v3.0](license.txt).

EasyPost is a trademark of its owner. This project is not affiliated with or endorsed by EasyPost.
