## EasyPost Shipping

Ship ERPNext orders with [EasyPost](https://www.easypost.com): compare carrier rates, buy and print labels, and
track every parcel from the Shipment.

It works like [ERPNext Shipping](https://github.com/frappe/erpnext-shipping), with EasyPost as the provider.

### Key Features

- **Rates and labels**: Compare the rates of your EasyPost carrier accounts for a Shipment, buy a label, print it, and cancel or refund it.
- **Estimate shipping**: Show the shipping cost on a Quotation or a Sales Order, and add it as a charge.
- **Shipping Label**: Choose what the TO part of the label shows, from the Quotation to the Shipment, with the PO, REF, INV and DEPT references.
- **Customer shipping accounts**: Bill the label to the carrier account of a customer.
- **Customs**: Customs forms for international and military addresses.
- **Tracking**: Follow the status of each parcel, and send tracking emails to the customer.

### Requirements

- Frappe and ERPNext version 16
- An EasyPost account, with the carrier accounts that you use

### Installation

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app https://github.com/UnifyXperts/EasyPost_Shipping --branch version-16
bench --site $SITE install-app easypost_shipping
```

Then open **EasyPost Settings**, enter your EasyPost API keys, and click **Sync Carrier Accounts**.

### Documentation

The user guides are in [docs/wiki](docs/wiki):

- [EasyPost Settings](docs/wiki/easypost-settings.md)
- [Quotation and Sales Order](docs/wiki/easypost-sales-order.md)
- [Shipment](docs/wiki/easypost-shipment.md)
- [Customer Shipping Accounts](docs/wiki/easypost-customer-shipping-accounts.md)

### Contributing

This app uses `pre-commit` for formatting and linting. Install
[pre-commit](https://pre-commit.com/#installation) and turn it on for this repository:

```bash
cd apps/easypost_shipping
pre-commit install
```

Run the tests on a site that has ERPNext, with `allow_tests` set:

```bash
bench --site $SITE run-tests --app easypost_shipping
```

### License

MIT
