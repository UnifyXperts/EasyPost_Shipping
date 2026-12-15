# EasyPost Settings

## 1. Purpose

To define how to set up the EasyPost integration, and what each setting does.

## 2. Scope

This procedure applies to the System Manager. Do it once at the start. Do it again when a key, a carrier account, a unit or the label size changes.

## 3. Before You Start

- An EasyPost account with at least one carrier account.
- The API keys from the EasyPost dashboard. The test key starts with `EZTK`. The production key starts with `EZAK`.
- A User for the pickup contact, with a Full Name, an Email and a Phone (optional, see 5.6).
- A default outgoing Email Account, to send tracking emails (optional, see 5.7).

## 4. Open the Page

Click the **EasyPost Shipping** icon in the dock, then click **EasyPost Settings**. You can also search for "EasyPost Settings".

The page has three tabs. A line at the top of every tab shows the state: EasyPost is off, the test environment, or production.

| Tab | What is on it | Section |
| --- | --- | --- |
| **Connection** | **EasyPost Account**: Enabled and Use Test Environment. **API Keys**. **Tracking Webhook**. | 5.1, 5.5 |
| **Shipping** | **Carrier Accounts**. **Parcels**: units and box weight. **Labels and Pickup**: Label Size and Default Pickup Contact. **Military Addresses**. **Shipping Charges**. | 5.2, 5.3, 5.4, 5.6, 5.9, 5.10 |
| **Customers** | **Tracking Emails**. **Customer Shipping Accounts**. | 5.7, 5.8 |

The **Sync Carrier Accounts** button is at the top right of every tab.

📷 Screenshot placeholder: EasyPost Settings page

## 5. Procedure

### 5.1 Connect to EasyPost

Open the **Connection** tab.

1. Enter the **Test API Key**.
2. Enter the **Production API Key**.
3. Tick **Use Test Environment** to use the test key. Clear it to use the production key.
4. Tick **Enabled**.
5. Click **Save**.

The app checks the key when you save. If the key is wrong, the page shows "Invalid EasyPost API Key".

A label that you buy in the test environment is not valid for shipping. Clear **Use Test Environment** before real shipping.

📷 Screenshot placeholder: API keys and the Enabled check

### 5.2 Sync the Carrier Accounts

Open the **Shipping** tab.

1. Click **Sync Carrier Accounts**.
2. Read the **Carrier Accounts** table. The app fills it from the EasyPost account that matches the key in use.
3. Clear **Enabled** on each account that must not be rated.
4. Click **Save**.

The table has these columns:

| Column | Meaning |
| --- | --- |
| Enabled | The app rates this account. |
| Carrier | The carrier name, for example FedEx, UPS or USPS. |
| Carrier Account ID | The ID of the account in EasyPost. |
| Description | The name of the account in EasyPost. |
| Billing Type | `carrier` is an account that you brought to EasyPost. `easypost` is an account that EasyPost provides. |

If the table is empty, the app rates every account. Sync again when you add or remove an account in EasyPost. The sync keeps your **Enabled** choices.

The sync also makes a **Parcel Service** for each carrier.

📷 Screenshot placeholder: Carrier Accounts table


The sync also adds the services of each carrier to **Parcel Service Type**, for example FedEx Ground or USPS Priority. These are the services in the **Shipping Service** field of the Sales Order, the Delivery Note and the Shipment. A new service is enabled. A service that is there already is not changed, so a service that you disabled stays disabled. If EasyPost does not give the services, the page says so, and the accounts are synced anyway.

When **Compare Rates** or **Estimate Shipping** quotes a service that is not in the list, the app adds it, enabled. To hide a service from the rates and the Shipping Service field, disable it in **Parcel Service Type**.

### 5.3 Set the Parcel Units

Open the **Shipping** tab.

1. Set **Parcel Weight UOM**. The default is Pound.
2. Set **Parcel Length UOM**. The default is Inch.
3. Set **Box Tare Weight**. This is the weight of an empty box, in the weight unit above.

The app uses **Box Tare Weight** when you click **Get Parcels** without a Parcel Template. A template has its own empty-box weight.

Every weight and size on a Shipment, a Parcel Template and a Packing Slip uses these units. If you change a unit, the numbers stay the same. Update the templates and the weights yourself.

The Shipment shows a note under the parcel table with the units that apply.

### 5.4 Set the Label Size

Open the **Shipping** tab.

1. Select the **Label Size**: `4x6`, `4x8` or `8.5x11`. The default is `4x6`, for thermal printers.
2. Click **Save**.

When you print a label, print the PDF at "Actual size". Do not use "Fit to page".

Some carriers send labels only on a letter page. The app builds the PDF itself from an image, so every carrier prints at the size that you set. A label that was bought before you changed the size keeps its size.

### 5.5 Set Up the Tracking Webhook (Optional)

Open the **Connection** tab.

Without a webhook, the tracking updates once a day, and when you click **Update Tracking**. With a webhook, EasyPost sends each change within a minute.

1. Copy the **Webhook URL** from this page.
2. Open the EasyPost dashboard, and add a webhook with that URL.
3. Enter a secret in EasyPost.
4. Enter the same secret in **Webhook Secret** here.
5. Click **Save**.

The app refuses a call that has a wrong signature. The **EasyPost Log** shows these calls.

### 5.6 Set the Default Pickup Contact (Optional)

Open the **Shipping** tab.

ERPNext sets the **Pickup Contact Person** of a Shipment to the logged-in user. To use one person for all Shipments:

1. Select the **Default Pickup Contact**. It is a User.
2. Click **Save**.

The User needs a Full Name and an Email. The page refuses a disabled User or a User without an Email. It warns if the User has no Phone.

Every new Shipment that picks up from the company then gets this contact. This holds for Create → Shipment on a Delivery Note, for a new Shipment and for the API. A contact that someone picks by hand stays. A Shipment that is already saved does not change.

The label also needs a phone that starts with `+`. Enter it on the pickup Address, or in the **Phone** field of the User.

### 5.7 Send Tracking Emails (Optional)

Open the **Customers** tab.

The app can email the tracking of each Shipment to the customer, once a day. A Shipment is not sent when another app emails that customer itself, for example a store integration.

1. Find the **Tracking Emails** section.
2. Tick **Send Tracking Emails**.
3. Enter **Send At**. It is the time of the day, in the System Default Timezone.
4. Select the **Tracking Email Template**. It is an Email Template. The app makes **EasyPost Tracking Email** and selects it for you.
5. Set **Look Back Days**. The default is 3. The app sends only Shipments that changed in this many days.
6. Set **Tries for a Failed Email**. The default is 3. When an email fails, the app tries again once a day, up to this many times for one tracking number. Then it stops. A Shipment without an **Email Address** is not tried again until it has one.
7. Click **Save**.

Make sure the site has a default outgoing Email Account. Without it, no email goes out.

The app runs a check every 10 minutes. It sends once a day, at the first check after **Send At**. Nothing is sent while **Use Test Environment** is ticked, because the tracking numbers of the test environment are not real. The page warns you when both are ticked.

**Change the email text.** Open the Email Template **EasyPost Tracking Email**, and edit **Subject** and **Response**. The template is HTML with Jinja. These values are available:

| Value | Meaning |
| --- | --- |
| `customer_name` | The name of the customer. |
| `sales_orders` | The Sales Orders of the Shipment. |
| `carrier` | The carrier. |
| `tracking` | One entry for each parcel, with its `number` and `url`. |
| `previous_tracking` | The number that this email replaces. It is set only for an amended Shipment. |
| `items` | The items, with `item_name`, `item_code`, `qty` and `uom`. |
| `company_name`, `company_logo_url`, `company_email`, `company_website` | The details of the pickup company. |
| `doc` | The Shipment. |

A later update of the app keeps your edits of the template. To start again, delete the Email Template. The next update makes it again.

For what happens to each Shipment, see [Shipment with EasyPost](easypost-shipment.md), section 3.9.

### 5.8 Customer Shipping Accounts

Open the **Customers** tab.

**Bill Customer Shipping Accounts** and **If the Customer's Account Cannot Be Billed** decide how the app treats a customer that pays with its own carrier account. Both are described in **Customer Shipping Accounts**, with the test to do before you turn billing on.

### 5.9 Ship to US Military Addresses (Optional)

Open the **Shipping** tab.

A Shipment to a US military address (APO, FPO or DPO) needs a customs form. This setting is **off** by default.

1. Find the **Military Addresses** section.
2. Tick **Ship to US Military Addresses**.
3. Click **Save**.

When the setting is off, **Compare Rates** refuses a Shipment to a military address. The message says to turn the setting on, or to book the label on the carrier site and use **Tools → Add Label Made Elsewhere**. You can still save and submit such a Shipment.

When the setting is on, the **Description of Content** is required on these Shipments, every item needs a **Weight Per Unit**, and the app sends the customs form. For the steps, see [Shipment with EasyPost](easypost-shipment.md), section 9.

Check the rules for your goods before you turn this on. USPS limits what can go to each military ZIP (Publication 52).

### 5.10 Shipping Charges (Optional)

Open the **Shipping** tab.

The app can charge the customer for shipping. The charge is one row of **Sales Taxes and Charges**. This is off by default.

1. Find the **Shipping Charges** section.
2. Tick **Add Shipping Charges**.
3. Set the **Shipping Markup**. The default is 25, which charges 125% of the rate of the carrier.
4. Select the **Shipping Charge Account**. Use the same account as the **Shipping Account Head** in **TaxJar Settings**. TaxJar takes a row on that account as shipping, and taxes it by the rules of each state.
5. Select how the charge is split when the order is invoiced in parts, in **Split Shipping Charge**:
   - **Prorate** (the default): each invoice gets the part of the order that it bills.
   - **Full on First Invoice**: the first invoice gets the whole charge, and the next invoices get what is left.
6. Tick **Credit Shipping on Returns** if a credit note must give back the shipping of the returned items. It is off by default.
7. Click **Save**.

When it is on:

- **Estimate Shipping** on a draft Sales Order asks you to confirm the charge (the rate plus the markup), and adds it to the Sales Order.
- The invoices of the Sales Order, together, never charge more than the charge of the Sales Order. Each invoice gets its share, also an invoice made from a Delivery Note.
- With **Prorate**, the share is the part of the order that the invoice bills, by weight. When an item of the order has no weight, the share is by value. The invoice that completes the order gets what is left, so the shares add up to the charge of the Sales Order.
- With **Full on First Invoice**, the first invoice gets the whole charge, and the next invoices get what is left, which is nothing unless the first charge was changed.
- Each Delivery Note shows its share in the same way. It is for information: the invoices charge the customer.
- The app works the share out when you save a draft, and again when you submit it. So the share is right also when other invoices were submitted after you saved the draft.
- You can change the charge on a draft. The app keeps the amount that you typed, and the next invoice gets what is left.
- A return gives back no shipping. With **Credit Shipping on Returns**, a credit note gives back the shipping of the returned items, in the same way as the split, but never more than the invoices charged. You can also type a shipping credit on the return. The app keeps it.

Example: a Sales Order has a shipping charge of $10 and two items of the same weight. Each item is invoiced on its own invoice, and then one item is returned on a credit note.

| Document | Prorate | Full on First Invoice |
| --- | --- | --- |
| First invoice (item 1) | $5 | $10 |
| Second invoice (item 2) | $5, what is left | $0, what is left |
| Credit note of item 1, **Credit Shipping on Returns** off | $0 | $0 |
| Credit note of item 1, **Credit Shipping on Returns** on | −$5 | −$5 |

If you change the first invoice to $8, the second invoice gets $2 with either method.

## 6. Related Setup

These records are not on the settings page. Make them once.

| Record | What to do |
| --- | --- |
| Parcel Service | One for each carrier. The sync makes them. |
| Parcel Service Type | One for each service of a carrier, for example FedEx Ground. **Sync Carrier Accounts** adds them, and **Compare Rates** and **Estimate Shipping** add a service that they quote and that is missing (see 5.2). You add one by hand only for a service that EasyPost has not given yet. Tick **Show in Preferred Services List** for the services that you use most. They show first in the rate list. Disable a service to hide it from the rates and from the **Shipping Service** field. If no type is enabled, the rate list shows every service of the enabled accounts. |
| Parcel Template | One for each standard box: the name, the length, the width, the height and the weight of the empty box. You can import templates from a spreadsheet. |
| Address | Tick **Is Residential** on home delivery addresses. Enter a phone that starts with `+` on the pickup Address. Enter the **First Name**, **Last Name** and **Company** of the person and the company that receive the parcel. The Shipping Label uses them for Name and Attention. |
| Customer Shipping Account | One for each carrier account of a customer that pays for its own shipping: the customer, the carrier, the account number and its billing postal code. Add them by hand or with **Data Import**. See [Customer Shipping Accounts](easypost-customer-shipping-accounts.md). |

## 7. Logs

**EasyPost Log** keeps each call to EasyPost and each webhook call, with the request, the answer, the HTTP status and the time. The log links to the Shipment. System Manager and Stock Manager can read it. Rows are deleted after 30 days. Change the days in **Log Settings**.

## 8. Troubleshooting

| Message or problem | Cause and fix |
| --- | --- |
| Invalid EasyPost API Key | The key does not match the environment. Check **Use Test Environment**, and enter the right key. |
| Please enable EasyPost Shipping | Tick **Enabled** and save. |
| EasyPost returned no rates | No carrier account is enabled, or the carrier does not serve the route. Click **Sync Carrier Accounts** and check the **Enabled** column. |
| Pickup phone is required | Enter a phone that starts with `+` on the pickup Address, or in the **Phone** field of the pickup contact User. |
| The tracking email is not sent | Check that **Send Tracking Emails** is ticked and **Use Test Environment** is clear. Check that the site has a default outgoing Email Account. A Shipment with a failed email shows **Email Failed** in the list. |
| The webhook calls are refused | The secret in EasyPost is not the same as **Webhook Secret**. Enter the same secret in both. |
| Rates for the customer's account are empty | Check the account number and the billing postal code of the Customer Shipping Account. |

## 9. Important Notes

- Only a System Manager changes these settings.
- Test with the test key first. Clear **Use Test Environment** for real labels.
- Keep the production key secret. The page shows it as a password.
