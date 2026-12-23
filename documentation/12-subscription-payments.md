# Subscription checkout and mobile money

## Trial flow

A workspace owner selects its paid tier and starts one ten-day trial. The Django app records the trial against that selected tier and opens the dashboard immediately. Starting the trial does not call Stripe or PayPal and does not collect a card, wallet number or other payment detail.

After trial expiry, the workspace is locked by the existing subscription entitlement checks. Its billing page offers the paid checkout form. Provider confirmation arrives through a verified webhook before paid access is granted.

## Card payments through Stripe

Card checkout uses Stripe-hosted Checkout. It starts a monthly subscription when the buyer completes checkout. The Stripe checkout does not create another trial. Stripe webhooks update local subscription status.

Set server-side `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`. Register `/billing/stripe/webhook/` for `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted`, `checkout.session.completed` and `checkout.session.expired`. Use test-mode keys and webhook secrets in staging.

## PayPal recurring subscriptions

The PayPal integration creates a recurring subscription using a PayPal monthly USD plan configured for the selected Nexalix tier. The buyer is redirected to PayPal to approve the recurring charge. Local access changes only after a verified PayPal subscription webhook.

Set the following secrets and IDs on the Django server. Keep sandbox IDs with sandbox credentials and production IDs with live credentials.

- `PAYPAL_ENVIRONMENT=sandbox` for development or staging. Use `live` only with production credentials.
- `PAYPAL_CLIENT_ID` and `PAYPAL_CLIENT_SECRET`
- `PAYPAL_WEBHOOK_ID`
- `PAYPAL_PLAN_ID_STARTER_USD`, `PAYPAL_PLAN_ID_PROFESSIONAL_USD`, `PAYPAL_PLAN_ID_BUSINESS_USD` and `PAYPAL_PLAN_ID_ENTERPRISE_USD`

Create one active PayPal subscription plan per listed tier. Each plan should charge the matching USD price every month and should not add another free trial. Enterprise checkout is restricted to organization workspaces. Register `/billing/paypal/webhook/` for subscription created, activated, updated, suspended, cancelled, expired and payment-failed events. PayPal webhook signatures are verified against PayPal before subscription state is changed.

The PayPal plan IDs and all credentials are deployment settings. They are not included in mobile or desktop applications.

## Mobile money market setup

The market-specific collection routes are:

| Country | Currency | Providers |
| --- | --- | --- |
| Kenya | KES | M-Pesa, Airtel Money |
| Uganda | UGX | Airtel Money, MTN MoMo |
| Rwanda | RWF | Airtel Money, MTN MoMo |
| South Sudan | SSP | MTN MoMo |

Mobile-money customers review a local amount before the app sends a one-time wallet prompt. The amount uses the latest published daily USD conversion rate and is rounded to the nearest whole local currency unit. Each subscription month requires a separate customer-approved wallet request. Card and PayPal users in the United States and other USD markets continue to pay the USD plan price.

Set `EXCHANGE_RATE_API_KEY` for local currency quotes. The app does not guess a rate when the FX service is unavailable or the published quote is more than three days old. The rate provider calls out possible differences between its reference rate and actual available market rates for SSP; the selected SSP path therefore needs merchant reconciliation and finance review.

Configure provider credentials per market on the Django server:

- M-Pesa: `MPESA_ENVIRONMENT`, `MPESA_CONSUMER_KEY`, `MPESA_CONSUMER_SECRET`, `MPESA_SHORTCODE`, `MPESA_PASSKEY`, and a public HTTPS `MOBILE_MONEY_CALLBACK_BASE_URL`.
- Airtel Money: `AIRTEL_ENVIRONMENT` and `AIRTEL_CLIENT_ID_*` / `AIRTEL_CLIENT_SECRET_*` for KE, UG and RW.
- MTN MoMo: `MTN_MOMO_BASE_URL`, `MTN_MOMO_COLLECTION_KEY_*`, `MTN_MOMO_API_USER_*` and `MTN_MOMO_API_KEY_*` for UG, RW and SS. Use the target environment corresponding to each market.

Provider status is queried server-to-server before a payment is marked paid. M-Pesa and MTN callbacks trigger that status query; Airtel status can be checked from the payment page. Customer-supplied browser responses never grant access. Provider HTTP timeouts remain in a reconciliation state so a possibly accepted wallet prompt is not duplicated.

Schedule `python manage.py expire_mobile_money_quotes` at least hourly to expire unconfirmed quotes and clear their temporary wallet numbers. The app also performs this cleanup when a new quote is requested or an old quote is confirmed.

Production collections require Nexalix merchant accounts, credentials, callback allowlisting and go-live approval from the relevant provider. South Sudan's MTN Open API migration is currently marked in progress in MTN's developer portal; MTN must confirm production enablement for that market before launch.

- [Safaricom Daraja collection APIs](https://developer.safaricom.co.ke/apis/MpesaExpressSimulate)
- [Airtel Africa Developer Portal](https://developers.airtel.africa/)
- [MTN MoMo API onboarding](https://developers.mtn.com/getting-started)
- [ExchangeRate-API latest-rate endpoint](https://www.exchangerate-api.com/docs/standard-requests)
