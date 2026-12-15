# Customer Shipping Accounts

## 1. Purpose

Some customers pay for the shipping with their own carrier account, for example their FedEx account. This page explains how to add these accounts, how to use them on an order, and how the app bills them.

## 2. Scope

This applies to Sales and Stock users who make Sales Orders, Delivery Notes and Shipments, and to the System Manager who sets up the billing.

**Status:** the feature is built, and billing is **off**. While it is off, the app does not bill a customer's account. It stops the label instead, or asks you to confirm a label on your own account. Turn billing on only after the test in 5.4.

## 3. Before You Start

- EasyPost is set up in **EasyPost Settings**, and **Sync Carrier Accounts** was clicked. The app then knows which carrier accounts are yours.
- You have the customer's account number and the billing postal code that the carrier has for it.

## 4. How It Works

- The customer's account number goes to EasyPost with the rate request. The label is made on your own carrier account, and the carrier bills the shipping to the customer.
- EasyPost bills the sender, which is you, when a carrier cannot bill the customer. EasyPost does not say so. So the app bills a customer's account only for the carriers that you allow, and only through your own carrier accounts.
- USPS cannot bill the receiver. A customer's USPS account cannot be used.

## 5. Procedure

### 5.1 Add an Account for a Customer

1. Open the Customer, and click **View → Shipping Accounts**. You can also open **Customer Shipping Account** from the sidebar.
2. Click **Add Customer Shipping Account**.
3. Select the **Customer** and the **Carrier**.
4. Enter the **Account Number**. The app shows only its last four digits after you save.
5. Enter the **Billing Postal Code**. This is the postal code that the carrier has for the account.
6. Leave **Billing Country** empty for the United States.
7. Tick **Default for This Customer** if new orders of the customer use this account.
8. Click **Save**.

A customer can have many accounts. Only one account can be the default.

📷 Screenshot placeholder: Customer Shipping Account form

### 5.2 Import Many Accounts

You can load a list of accounts with **Data Import**:

1. Open **Data Import**, and click **New**.
2. Select the document type **Customer Shipping Account**, and **Insert New Records**.
3. Click **Download Template**. Fill in one row for each account: Customer, Carrier, Account Number, Billing Postal Code, and Default for This Customer.
4. Attach the file, and click **Start Import**.

The Carrier must be the name of a **Parcel Service**, for example FedEx or UPS.

### 5.3 Use an Account on an Order

The Sales Order, the Delivery Note and the Shipment have **Bill Shipping To**: **Our Account** or **Customer Account**.

- A new document takes the **default account** of its customer. **Bill Shipping To** shows **Customer Account**, and **Customer Shipping Account** shows the account.
- A Shipment takes the account of its first Delivery Note that has one.
- If the document has a **Shipping Service**, its carrier must be the carrier of the account.
- To use your own account for one order, set **Bill Shipping To** to **Our Account**.
- You can change the choice on each document, until the label is bought.

The Shipment form shows a message about who pays. **Label Billed To** shows the result after the purchase.

### 5.4 Turn On Billing

A System Manager does this once.

1. In **EasyPost Settings**, click **Sync Carrier Accounts**. An account that EasyPost provides cannot bill a customer. Only your own carrier accounts can.
2. Open each carrier in **Parcel Service**. Tick **Customers Can Pay With Their Own Account** only for a carrier that EasyPost confirms. Start with FedEx.
3. Buy one label for a test customer that has a real FedEx account. Look at the carrier invoice. Make sure that the invoice charges the customer and not your company.
4. In **EasyPost Settings**, on the **Customers** tab, tick **Bill Customer Shipping Accounts**, and click **Save**.

Do step 3 before step 4. EasyPost does not tell the app who it billed.

### 5.5 Choose: Block or Warn

In **EasyPost Settings**, on the **Customers** tab, select **If the Customer's Account Cannot Be Billed**:

| Setting | What happens |
| --- | --- |
| Block (default) | The Shipment cannot compare rates or buy a label. A message says why and what to do. |
| Warn | The user must confirm that the label is billed to your company. A confirmed label shows "Company account, confirmed by" in **Label Billed To**, and the Shipment gets a comment. |

### 5.6 When the Label Is Blocked

1. Make the label on the carrier site, with the customer's account.
2. Open the Shipment, and click **Tools → Add Label Made Elsewhere**.
3. Enter the carrier and the tracking number.

The Shipment then tracks the parcel, and sends the tracking to Shopify.

## 6. System Behavior

| Situation | What the Shipment does |
| --- | --- |
| Our Account | The label is billed to your company. |
| Customer Account, billing is on, the carrier is allowed, and you have your own account for it | **Compare Rates** shows only that carrier. The rate list says "Price (billed to the customer)". The carrier bills the customer. |
| Customer Account, in any other case | **Block**: the buttons for rates and labels are hidden, and a message says why. **Warn**: a confirmation asks if the label is billed to your company. |

- **Estimate Shipping** on a Sales Order that is billed to the customer's account shows the rates for that account and carrier only.

## 7. Privacy

- The account number is a password field. Only its last four digits show on screen.
- The **EasyPost Log** hides the number in the saved requests and answers.

## 8. Important Notes

- Billing a customer's account has not been tested with a real label yet. Do the test in 5.4 first.
- A label that a customer's account paid for may not be refundable through EasyPost.
- USPS cannot bill the customer.
