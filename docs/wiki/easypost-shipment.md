# Shipment with EasyPost

## 1. Purpose

To define the standard procedure for creating a Shipment from a Delivery Note, comparing carrier rates through EasyPost, buying and printing the shipping label, and following the parcel. It also defines what to do when a Shipment changes or is cancelled.

## 2. Scope

This procedure applies to all outbound parcels that ship through the EasyPost integration.

The EasyPost setup is in the page [EasyPost Settings](easypost-settings.md). Do that setup first.

## 3. Procedure

### 3.1 Create a Shipment

Navigation: open a submitted Delivery Note, then click **Create → Shipment**.

The Shipment takes these values from the Delivery Note:

- The customer, the delivery address and the delivery contact.
- The pickup company and the pickup address.
- The **Value of Goods**.
- The **Pickup Contact Person**. This is the **Default Pickup Contact** from EasyPost Settings. If no default is set, it is the logged-in user.
- The **Shipping Service**, if the Sales Order or the Delivery Note has one.

The **Pickup Date** is today.

The **Shipping Label** section comes from the Sales Order: Name and Attention (from the **Company**, **First Name** and **Last Name** of the address, if it has them), the address lines, City, State, ZIP, Country, Phone and Email, and the **Label References** REF, PO, INV and DEPT. The label uses these values, not the Shipping Address. See [Shipping on a Quotation and a Sales Order](easypost-sales-order.md), sections 4.1 and 4.2. You can still change them on the Shipment, until the label is bought. A change asks for **Compare Rates** again.

The **Phone** of the delivery contact is filled from the **Phone** of the Shipping Label, else from the selected Contact, else from the Customer Address. If none has a number, the field is empty. It is the phone that goes on the label. Some carriers, such as UPS and FedEx, refuse a label without a recipient phone. If the field is empty, enter the number. It changes this Shipment only, and it is not saved on the Contact. You can change it until the label is bought. A number that you type stays, also when you change the delivery Address or Contact. The app replaces only a number that it filled in itself. To get the number of the Contact again, clear the field and save.

The **Delivery Notes** section has two tables.

The **Shipment Delivery Note** table has one row for each Delivery Note. Its **Value** is the grand total of the note. The **Value of Goods** is the sum of these values. A Delivery Note can be in the table only once.

The **Items** table is below it. You cannot edit it. It has one row for each item of each Delivery Note:

| Column | Meaning |
| --- | --- |
| Delivery Note | The note that the item is on. |
| Item and Item Name | The item. |
| Qty and UOM | The quantity and its unit. |
| Total Weight and Weight UOM | The weight of the item row, from the Delivery Note. |

The app fills the Items table when you add or remove a Delivery Note, and when you save the draft. A submitted Shipment keeps its Items.

The section also shows the **Sales Order** of the Delivery Notes as a link, with its **Customer PO** and its **Marketplace Order ID**, for example the Shopify order number. The app fills them when you add a Delivery Note and when you save. You can select another **Sales Order**, and then the **Customer PO** and the **Marketplace Order ID** come from it. You can also type another **Customer PO**, and it stays. The **Marketplace Order ID** cannot be changed. When you add or remove a Delivery Note, the link shows the Sales Order of the notes again. When the Delivery Notes are of more than one Sales Order, the link shows the first one, and a message names the others. The three fields are also columns that you can add to the Shipment list, to find a Shipment by its order, its PO or its tracking number.

An item with a weight of 0 has no **Weight Per Unit** on the Item. Set it on the Item.

📷 Screenshot placeholder: new Shipment created from Delivery Note

### 3.2 Choose Who Pays

**Bill Shipping To** shows **Our Account** for most orders. The label is then billed to your company.

If the customer pays with their own carrier account, see [Customer Shipping Accounts](easypost-customer-shipping-accounts.md).

### 3.3 Enter Parcel Details

Use one of these ways.

**One box, or the weight is not known:**

1. Select a **Parcel Template** if the box is a standard box.
2. Click **Get Parcels**.
3. If you selected no template, enter the **Length**, **Width** and **Height** of the box.

**Many boxes:**

1. Before you submit the Delivery Note, make one **Packing Slip** for each box. Put the items of that box on the slip.
2. Submit the Packing Slips, then the Delivery Note.
3. Create the Shipment, select a **Parcel Template**, and click **Get Parcels**.

**Enter by hand:** in the **Shipment Parcel** table, enter the **Length**, **Width**, **Height**, **Weight** and **Count** (the number of identical boxes).

How **Get Parcels** works:

- It makes one parcel for each submitted Packing Slip. Without Packing Slips, it makes one parcel for all the items.
- The **Parcel Template** gives the size of every parcel. One template applies to all parcels. If the boxes differ, change the size of those parcels by hand.
- The weight of a parcel is the weight of its items plus the weight of the empty box. For a Packing Slip with a gross weight above its net weight, the gross weight is used.
- Without a template, the empty box weighs the **Box Tare Weight** from EasyPost Settings.
- It replaces the existing parcel rows, after you confirm.

The **Total Weight** is added up when you save. A parcel needs a weight and a size. EasyPost refuses a parcel without them.

To save a size that you entered by hand, click **Add Template**. You can import templates from a spreadsheet.

Weights and sizes use the units from EasyPost Settings. The Shipment shows a note with the units under the parcel table.

📷 Screenshot placeholder: Shipment Parcel table with template selector

### 3.4 Enter Shipment Details

1. Confirm the **Value of Goods**.
2. Confirm the **Pickup Date** and the **Pickup From / To** times. EasyPost does not use them.
3. Confirm the **Pickup Contact Person**. Change it if another person ships this parcel.
4. Enter a **Shipping Service** only if the customer chose one. The Shipment then rates and buys only that service.

**Description of Content** is optional. EasyPost does not use it.

The label needs a phone that starts with `+`. The app reads it from the pickup Address. If the Address has none, it reads the **Phone** of the pickup contact. The Shipment shows an error if there is no phone.

### 3.5 Submit

Click **Submit**.

### 3.6 Compare Rates and Buy the Label

Use the way that matches the Shipment.

**The Shipment has a Shipping Service:**

1. Click **Buy Label**.
2. Read the carrier, the service and the price in the message.
3. Click **Yes**. The label is bought.

**The Shipment has no Shipping Service:**

1. Click **Compare Rates**. If the Shipment has many parcels, confirm the message.
2. Select a carrier and a service in the rate list. Preferred services show first.
3. The label is bought.

To pick another service for a Shipment with a Shipping Service, click **Tools → Compare Rates**. The app asks you to confirm.

Rates are made for the addresses, contacts and parcels that the Shipment has at that moment. If one of them changes after the rates, **Buy Label** refuses with "The details of this Shipment changed after the rates were made". Click **Compare Rates** again.

After the purchase, the Shipment status is **Booked**. The Delivery Notes get the carrier, the tracking number and the tracking link.

📷 Screenshot placeholder: EasyPost shipping rates list

### 3.7 Print the Label

1. Click **Tools → Print Shipping Label**.
2. Print the PDF at "Actual size". Do not use "Fit to page".

The PDF has one page for each parcel. The page size is the **Label Size** from EasyPost Settings, `4x6` by default, for thermal printers. This holds for every carrier, FedEx included.

### 3.8 Track the Shipment

The tracking updates by itself: when EasyPost sends a change (if the webhook is set up), and once a day. To update it now, click **Tools → Update Tracking**. To open the carrier page, click **View → Track Status**.

**Tracking Status** shows the status that EasyPost reports. Nobody can edit it.

**Tracking Status Info** gives the details of the parcels. Each detail shows once, with the number of parcels that have it, for example "arrived_at_destination (7), out_for_delivery (3)". A very long text is cut and ends with "...". **AWB Number** holds the tracking number of every parcel, separated by commas.

| Status | Meaning |
| --- | --- |
| Unknown | The carrier has not sent a status yet. |
| Pre-Transit | The label exists, and the carrier has not received the parcel. |
| In Transit | The parcel is on its way. |
| Out for Delivery | The parcel is on the delivery vehicle. |
| Available for Pickup | The parcel waits at a pickup point. |
| Delivered | The parcel is delivered. |
| Return to Sender | The parcel goes back to the sender. |
| Failure | The carrier could not deliver the parcel. |
| Cancelled | The label is cancelled. |
| Error | EasyPost could not track the parcel. |

For a Shipment with many parcels, a problem on any parcel is the status. Otherwise the status is that of the slowest parcel. So the Shipment is **Delivered** only when every parcel is delivered.

When the Shipment is **Delivered**, its status changes to **Completed**. The Shipment list shows a green **Completed** pill.

### 3.9 Tracking Email to the Customer

The app can email the tracking to the customer once a day. The setup is in [EasyPost Settings](easypost-settings.md), section 5.7.

**The Email Address.** The Shipment has an **Email Address** field. The app fills it when you create the Shipment, from the selected **Contact**. If the Contact has no email, it uses the email of the Customer **Address**. You can change it, also after you submit. The app fills it again only when you change the delivery Address or Contact.

**When it is sent.** The email goes out once a day at the time in the settings. It is sent for a submitted Shipment that has a tracking number and that is not delivered yet. A Shipment is sent only once. A cancelled Shipment is not sent.

**The result.** The Shipment shows **Tracking Email**, **Tracking Email Sent On** and a note:

| Tracking Email | Meaning |
| --- | --- |
| Sent | The customer got the email. It is in the timeline of the Shipment. |
| Skipped | The order is from a marketplace, such as Shopify. The marketplace sends its own email. |
| Failed | The email was not sent. The note says why. The Shipment shows a red alert and **Email Failed** in the list. The app tries again on the next days, up to the **Tries for a Failed Email** of EasyPost Settings (default 3), and the form shows the tries. A Shipment without an Email Address is not tried again until it has one, and it writes no Error Log. The **Send Tracking Email** button always works. |

**When the email fails.**
1. Read the note on the Shipment, or the **Error Log** with the title *Tracking Email Failed*.
2. If the **Email Address** is empty, enter it and save.
3. Click **Tools → Send Tracking Email**.

**Send again.** Click **Tools → Send Tracking Email** to send the email again, for any Shipment that has a tracking number. This also works for a skipped Shipment. It does not work while **Use Test Environment** is ticked.

**An amended Shipment.** The amended Shipment has a new tracking number, so the customer gets a new email. It says that it replaces the earlier number. If the old Shipment was not sent before you cancelled it, the customer gets only one email.

### 3.10 Tracking in Shopify

For a Shopify order, the app sends the carrier, the tracking number and the tracking link to Shopify. Shopify then shows the order as **Fulfilled**. This runs every 5 minutes, after the label is bought.

The **Shopify Fulfillment** field shows the result:

| Value | Meaning |
| --- | --- |
| Sent | Shopify has the tracking. |
| Skipped | The Shipment has no Shopify order, or no settings send tracking for it. |
| Failed | Shopify refused an order. A comment on the Shipment gives the reason. |

If a send failed, fix the cause, then click **Tools → Send Tracking to Shopify**. You can also click it to avoid the wait.

### 3.11 A Label Made Elsewhere

Use this when the label is made outside ERPNext, for example on the carrier site with a customer's account.

1. Submit the Shipment.
2. Click **Tools → Add Label Made Elsewhere**.
3. Select the **Carrier** and enter the **Tracking Number**.
4. Click **Add Label**.

EasyPost then tracks the parcel. The Shipment becomes **Booked**, and **Completed** when the parcel is delivered. Shopify gets the tracking. **Print Shipping Label** is not available, because EasyPost has no label for it.

## 4. Change or Cancel a Shipment

### 4.1 Before You Buy the Label

- **To change a detail on the Shipment:** if the Shipment is a draft, edit it. If it is submitted, click **Cancel**, then **Amend**, change it, and submit again. The new Shipment has a new name, so old rates cannot be bought.
- **To change an Address, a Contact or the pickup User:** change the record, then click **Compare Rates** again.
- **Shipping Service, Bill Shipping To and the customer account** can change on a submitted Shipment, until the label is bought.

### 4.2 After You Buy the Label

EasyPost cannot change a label. To change an address, a contact, a parcel or the service, you refund the label, and buy a new one.

1. Check the **Tracking Status**.
2. If the parcel is **In Transit**, **Out for Delivery**, **Available for Pickup** or **Delivered**, the app refuses the cancel. See the table below.
3. If the parcel is **Pre-Transit**, click **Cancel**.
4. Open the cancelled Shipment, and click **Refund Label**. Click **Yes** to confirm. **Label Refund** shows the answer.
5. Click **Amend**, and change what must change.
6. Submit, click **Compare Rates**, and buy the new label.

**Refund Label** is never automatic. Do not click it if the parcel was scanned.

An amended Shipment starts without a label. **Compare Rates** warns you if the cancelled Shipment still has a label that was not refunded.

**Label Refund** shows `Submitted`, `Refunded`, `Rejected` or `Not Applicable`. A refund can take days. The app updates the status each day. USPS refunds a label only within 30 days, and only if the parcel was not scanned. UPS and FedEx refund within 90 days.

| Where the parcel is | What the app does | What to do |
| --- | --- | --- |
| No label yet | The cancel works. | Amend and buy a label. |
| Pre-Transit | The cancel works. The label stays bought. | Refund the label, then amend. |
| In Transit | The cancel is refused. | Ask the carrier to intercept the parcel, or wait for the delivery and make a **Sales Return**. |
| Out for Delivery | The cancel is refused. | Wait for the delivery and make a **Sales Return**. |
| Delivered | The cancel is refused. | Make a **Sales Return**. |
| Return to Sender or Failure | The cancel works. | No refund is possible, because the label was used. |
| EasyPost cannot be reached | The cancel is refused. | Try again later. |

After a cancel, the app removes the carrier and the tracking from the Delivery Notes that still show this label.

**Shopify:** if Shopify already has the tracking number, the new label does not replace it. Change the tracking in Shopify by hand.

**A label made elsewhere** cannot be refunded here. Cancel it on the carrier site.

## 5. Returns

The app does not handle returns. It makes no return label, and it does not follow a return.

1. Make a **Sales Return** from the Delivery Note. This puts the stock back.
2. Make the return label on the carrier site.
3. Do the refund to the customer in Shopify or the payment tool.

Do not make a Shipment from a Sales Return.

## 6. Customer Shipping Accounts

Some customers pay for the shipping with their own carrier account. **Bill Shipping To** on the Shipment then shows **Customer Account**, and the Shipment rates and buys the label on that account, or stops it while billing is off. For the setup and the rules, see [Customer Shipping Accounts](easypost-customer-shipping-accounts.md).

## 7. System Behavior

- Stock is already deducted when the Delivery Note is submitted, before the Shipment is created.
- The app writes the carrier and the tracking to the Delivery Notes of the Shipment.
- Shopify orders get their tracking from Shopify. Other orders get a tracking email from the app, once a day (section 3.9).
- Every call to EasyPost is in the **EasyPost Log**, linked to the Shipment.
- A Pallet shipment cannot be booked with EasyPost.

## 8. Messages and Fixes

| Message | Fix |
| --- | --- |
| Pickup phone is required | Enter a phone that starts with `+` on the pickup Address, or in the Phone field of the pickup contact. |
| Parcel row: enter length, width and height | Enter the size of each parcel, or select a Parcel Template and click **Get Parcels**. |
| No weight on items | Set **Weight Per Unit** on the Item. |
| The details of this Shipment changed after the rates were made | Click **Compare Rates** again. |
| EasyPost returned no rates | Check the carrier accounts in EasyPost Settings. Check the address and the parcels. |
| The tracking email is not sent | See section 3.9. |
| The customs form needs the weight of each item | A US military address (APO, FPO, DPO) needs a customs form. Set **Weight Per Unit** on the Item, and save the Shipment again. |
| Shipments to a US military address are turned off | A System Manager must turn on **Ship to US Military Addresses** in EasyPost Settings. Or book the label on the carrier site, then click **Tools → Add Label Made Elsewhere**. |
| The customs value is above $2,500 | A warning, not an error. `NOEEI 30.37(a)` is for $2,500 or less. Enter the **AES ITN**, or the exemption that applies, in **Export Filing**. |
| Customs info error: missing required field: EEL or PFC | The value is above $2,500 and the **Export Filing** is empty. Enter the **AES ITN** or the exemption that applies. |
| Enter the Contents Explanation | The **Contents Type** is **Other**. Say what the goods are in **Contents Explanation**. |
| Enter the Description of Content | A US military address needs a customs form, and the form uses this text. Enter what the goods are, for example "PLA 3D printer filament, 1.75 mm". |
| The delivery address is in another country | The app does not send customs details for other countries. Book the label on the carrier site, then click **Tools → Add Label Made Elsewhere**. |
| The carrier has this parcel | You cannot cancel. See section 4.2. |
| Cancel Shipment first | **Refund Label** works only on a cancelled Shipment. |
| Full Name, Email or Phone of the user are mandatory | ERPNext asks this of the logged-in user when you pick the pickup company. Fill in the User. |

## 9. Important Notes

- Use Parcel Templates for standard boxes. Enter sizes by hand only for exceptions.
- Do not click **Refund Label** for a parcel that the carrier scanned.
- For a US military address (APO, FPO or DPO), the app sends a customs form with the order. A System Manager must turn on **Ship to US Military Addresses** in EasyPost Settings first. It is off by default, and **Compare Rates** refuses these addresses until then. Before you save the Shipment:
  - Enter the **Description of Content**. It is required for these Shipments. The form uses it as the description of every item.
  - Check the **Contents Type**. It shows for these Shipments only, and starts as **Merchandise**. Choose **Merchandise** only for goods that are sold. For a gift, a sample, returned goods or documents, choose that type. For **Other**, enter the **Contents Explanation**.
  - Check the **Export Filing**. It shows for these Shipments only, and starts as `NOEEI 30.37(a)`. That legend is for goods of $2,500 or less. EasyPost refuses to buy the label above that value without an Export Filing. For more, enter the **AES ITN** of the export filing, or the exemption that applies. When the value is above $2,500 and the legend is still the default, the app shows a warning. It does not stop you. Ask your customs broker which value to enter.
  - Set **Weight Per Unit** on each Item. The app refuses to save the Shipment when an item has no weight.
  - The form lists each item with its quantity, weight and amount from the Delivery Note. It is signed in the name of the pickup contact.
  - Only USPS quotes for these addresses.
- The tracking email is sent once for each tracking number. Use **Tools → Send Tracking Email** to send it again.
- The Shopify tracking is sent for Shopify orders only.
