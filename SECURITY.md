# Security Policy

## Supported Versions

We fix security problems in the latest release of the `version-16` branch, and in `develop`.

## Report a Problem

Do not open a public issue, a discussion or a pull request for a security problem.

1. Open the **Security** tab of this repository, and click **Report a vulnerability**.
2. If you cannot use the form, send an email to support@unifyxperts.com.

Tell us:

- The version or the commit that you tested.
- The steps that show the problem.
- What an attacker can do with it.

We reply to your report, and we tell you when the fix is released. Do not publish the problem until the fix is released.

## Areas to Check

These parts of the app handle data from outside ERPNext, secrets, or money:

- The tracking webhook. It accepts requests without a login, and checks the EasyPost HMAC signature of each request.
- The EasyPost API keys and the webhook secret. They are kept in Password fields of **EasyPost Settings**.
- The carrier account numbers of customers. They are kept in Password fields, and the **EasyPost Log** hides them.
- Buying a label. The server reads the values from the submitted Shipment, and refuses rates that are out of date or that belong to another Shipment.
