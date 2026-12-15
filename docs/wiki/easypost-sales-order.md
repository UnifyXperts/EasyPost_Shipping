# Shipping on a Quotation and a Sales Order

## 1. Purpose

This page explains how Sales sets up the shipping of an order on the Quotation or the Sales Order:

- what the shipping label shows: where the order goes, and the references, for example for a drop-ship order or a corporate customer that needs its PO on the label;
- a shipping cost estimate, and the shipping method, before the Delivery Note exists.

## 2. Scope

This applies to Sales and Stock users who work with Quotations and Sales Orders. The Shipping Label and the shipping method go to the Delivery Note, the Shipment and the Sales Invoice. Shipping staff only buy and print the label.

For a customer that pays with its own carrier account, see [Customer Shipping Accounts](easypost-customer-shipping-accounts.md).

## 3. Before You Start

- EasyPost is enabled in **EasyPost Settings**, and carrier accounts are synced.
- The Company has an address, because the parcel is sent from it.
- Each stock item has a **Weight Per Unit**, for the estimate.
- At least one **Parcel Template** exists. It is the box for the estimate.

## 4. Procedure

### 4.1 Check the Shipping Label

The **Shipping Label** section is what the TO part of the label shows. When you save the Quotation or the Sales Order, the app fills it from the **Shipping Address** and the **Contact**:

| Field | Filled with | On the label |
| --- | --- | --- |
| Name | The **Company** of the Shipping Address, else its **First Name** and **Last Name**. Without them, the customer name | The first line after TO, for example the company |
| Attention | The **First Name** and **Last Name** of the Shipping Address. Without them, the name of the Contact | The person who receives the parcel |
| Address Line 1, Address Line 2 | The lines of the Shipping Address | The street |
| City, State, ZIP, Country | The Shipping Address | The city, state, ZIP and country |
| Phone | The phone of the Contact, else of the Address. On a Shopify order, the Shopify shipping phone | The phone of the receiver |
| Email | The email of the Contact, else of the Address | The carrier can send delivery notices to it |

The **Address** has the fields **First Name**, **Last Name** and **Company**, below its title. They are the person and the company that the parcel goes to. A Shopify order fills them from the Ship To of the order. Fill them in for an address that you add by hand when the label needs a company or a person that is not the customer or the Contact. When you change them on the Address, a draft takes the new values on its next save, or when you select the Shipping Address again.

The **Label References** are empty. Fill them in when the customer needs them:

| Field | On the label |
| --- | --- |
| REF | The reference (REF) |
| PO | The PO box, for example the PO of the end customer |
| INV | The INV box |
| DEPT | The DEPT box |

📷 Screenshot placeholder: Shipping Label section

### 4.2 Change the Shipping Label

The **City**, the **State**, the **ZIP** and the **Country** are read-only. They always come from the **Shipping Address**, so the label and the tax go to the same place. To change them, select another **Shipping Address**, or create a new one with the **Create a new Address** link of that field. The label then fills in again, at once.

You can type over the other fields, for example for a drop-ship order or a special delivery instruction:

- **Name**, **Attention**, **Address Line 1**, **Address Line 2**, **Phone** and **Email**.
- The **Label References**: REF, PO, INV and DEPT.

Rules:

- A value that you type, or a field that you clear, stays when you save.
- When you select another **Shipping Address**, the app fills the whole Shipping Label again from it and from the Contact. Typed values are replaced.
- When you select another **Contact**, the app fills the **Phone** and the **Email** again from it.
- You can change the editable fields also after you submit the Sales Order, on the Delivery Note and on the Shipment, until the label is bought.
- The fields go to the Delivery Note, the Shipment and the Sales Invoice.

### 4.3 Tax and the Shipping Address

TaxJar works out the tax from the **Shipping Address**. The state and the ZIP of the label are the same as the Shipping Address, because they are read-only. An order that was saved before they were locked can still have another state or ZIP on its label. The app then shows a warning on save. Select the right Shipping Address to correct it.

### 4.4 Check the Label When You Submit

When you submit a Sales Order, a window shows the Shipping Label, the Label References and the Shipping Service. Check them.

- Click **Yes, Submit** when they are right.
- Click **Cancel** to go back and fix them. The Sales Order is not submitted.

### 4.5 Get a Shipping Estimate

1. Open the Quotation or the Sales Order. It can be a draft or submitted.
2. Click **Estimate Shipping** at the top of the form.
3. Select the **Parcel Template**.
4. Enter the number of **Boxes**. The default is 1. The weight of the order is split evenly over the boxes, and each box adds the empty weight of its template.
5. Click **Get Rates**.
6. Read the table. The cheapest rate is first, and the preferred services are marked.
7. Click **Select** on the service that you want.

The app then:

- saves the cost in **Estimated Shipping Cost**, and the details in **Estimate Details**;
- sets the **Shipping Service** to the selected service, if a Parcel Service Type matches it;
- adds a comment to the document.

No label is bought, and nothing is charged.

When **Add Shipping Charges** is on in EasyPost Settings, and the Quotation or the Sales Order is a draft, a window then shows the **Shipping Charge**: the rate plus the markup. Change it if needed, and click **Add to the Sales Order** (**Add to the Quotation** on a Quotation). The app adds the charge to **Sales Taxes and Charges** and saves the document. A submitted document cannot change its charges, so it gets only the estimate.

On a Quotation, the **Shipping Service** and the charge go to the Sales Order that you make from it. The estimate stays on the Quotation, so estimate again on the Sales Order if you need it there.

📷 Screenshot placeholder: Estimate Shipping dialog

### 4.6 What Happens Next

- The **Shipping Service** goes to the Sales Order, the Delivery Note and the Shipment. On the Shipment, **Compare Rates** quotes only that service. The actual rate can differ from the estimate, because the carrier bills by the final weight and size.
- With **Add Shipping Charges** on, each invoice gets its share of the shipping charge, and each Delivery Note shows its share. The invoices together never charge more than the charge of the Sales Order. See [EasyPost Settings](easypost-settings.md), section 5.10.

### 4.7 When the Order Changes

When the Shipping Address, the items, or who pays change, the Quotation or the Sales Order shows "The shipping estimate is out of date". Click **Estimate Shipping** again.

The rates are valid for 30 minutes after **Get Rates**. After that, click **Get Rates** again before you select.

## 5. System Behavior

- The Shipping Label takes the place of the Shipping Address on the label. Only the Address Line 3 of an address is not sent, because EasyPost has two street lines.
- The PO # and the Department are sent with the codes of their boxes (PO and DP). FedEx and UPS print them there. The Invoice # is sent as the invoice number of the label. Check one test label for each carrier that you use.
- A military address (APO, FPO or DPO) can be estimated only when **Ship to US Military Addresses** is on in EasyPost Settings.
- An address in another country cannot be estimated. The app does not send customs details for it.
- If the order is billed to the customer's carrier account, the rates are for that account and carrier only.
- Every call to EasyPost is in the **EasyPost Log**.

## 6. Messages and Fixes

| Message | Fix |
| --- | --- |
| Set the Shipping Address on the Sales Order | Select a Shipping Address, and save. |
| Company has no address | Add an address and link it to the Company. |
| The estimate needs the weight of each item | Set **Weight Per Unit** on the Item. |
| The Sales Order has no stock items to ship | An estimate needs at least one stock item. |
| The rates are too old | Click **Estimate Shipping** again. |
| No Parcel Service Type matches this service | The cost is saved, and the Shipping Service is not set. Add the service in **Parcel Service Type**, or choose the service on the Shipment. |
| Shipments to a US military address are turned off | A System Manager must turn on **Ship to US Military Addresses** in EasyPost Settings. |
| Check the Tax | The Shipping Label goes to another state or ZIP than the Shipping Address. The tax is worked out for the Shipping Address. Select the right Shipping Address if the tax must follow the label. |

## 7. Important Notes

- Typing in the Shipping Label changes only this order. The Address of the customer stays as it is.
- A carrier can cut a long PO or reference.
- The estimate assumes the same weight in each box. A real packing can differ.
- The estimate is not a quote from the carrier.
