# The Paddle Connection and its Mock

## Executive Summary

This document is the design for connecting DockB to Paddle, which sells its credit packs, and for a mock
Paddle that stands in for it during development and tests. None of it is implemented yet.
[`README_billing.md`](README_billing.md) describes what credits are and how they are used.

The mock lets the whole purchase be built and tested without a Paddle account: starting a purchase, paying,
receiving the credits, and refunds. DockB runs the same code against the mock and the real Paddle. Paddle's
own sandbox is used afterwards, for what a mock cannot show.

## 1. Three environments

| `DOCKB_PADDLE_ENVIRONMENT` | API address | Used for |
|----------------------------|-------------|----------|
| `mock` | `http://127.0.0.1:8002` | Development and automated tests |
| `sandbox` | `https://sandbox-api.paddle.com` | Checks before going live, with test cards |
| `live` | `https://api.paddle.com` | Real sales |

Without the setting, credit packs are not on sale and the purchase route answers `503 billing_unavailable`.

DockB refuses to start with `mock` unless `DOCKB_PUBLIC_URL` is a loopback address. On a public server the
mock would give credits to anyone.

Other settings are `DOCKB_PADDLE_API_KEY`, `DOCKB_PADDLE_WEBHOOK_SECRET`, `DOCKB_PADDLE_CLIENT_TOKEN` for the
checkout page, and the Paddle price id of each pack.

## 2. A purchase

1. The writer chooses a pack, and the editor calls `POST /api/billing/credits`.
2. DockB records a pending purchase, then creates a Paddle transaction with the pack's price and the purchase
   id in `custom_data`.
3. The editor opens the `checkout.url` that Paddle returns.
4. The writer pays. Paddle sends a `transaction.completed` webhook.
5. DockB checks the webhook and adds the credits. The editor asks for the balance until it changes.

The checkout address is a page on DockB's own site, `/editor/pay.html`, where Paddle's script, Paddle.js, opens
the payment window. Card and PayPal details go to Paddle and never reach DockB. The live site needs Paddle's
approval before this works; the sandbox does not.

Credits are added on `transaction.completed` and not on the earlier `transaction.paid`, because only the later
one says that Paddle has finished processing the sale. The account and the number of credits come from the
stored purchase. DockB also checks that the transaction's price and currency match it.

## 3. What DockB relies on

Checked against Paddle's documentation in December 2026.

### Requests

- `POST /transactions` with `items` (`price_id` and `quantity`) and `custom_data`.
- `GET /transactions`, filtered by status and date, for the daily check for missed payments. Pages hold at most
  30 and are followed through `meta.pagination.next` while `has_more` is true.
- Each request sends `Authorization: Bearer <key>` and `Paddle-Version: 1`.
- Amounts are strings in the currency's smallest unit, so `"1000"` is US$10.00.
- An error carries `error.type`, `error.code` and `error.detail`. A `429` carries `Retry-After`.

### Webhooks

Each has `event_id`, `event_type`, `occurred_at`, `notification_id` and `data`.

| Event | What DockB does |
|-------|-----------------|
| `transaction.completed` | Adds the credits. |
| `adjustment.created`, `adjustment.updated` with action `refund` and status `approved` | Removes the credits. |
| The same with action `chargeback` | Removes the credits. |
| The same with action `chargeback_reverse` | Adds them back. |
| Anything else | Records the event and does nothing. |

- **Signature.** `Paddle-Signature` is `ts=<seconds>;h1=<hex>`. The signature is the HMAC-SHA256 of `ts`, a colon and
  the raw body, keyed with the webhook secret. While a secret is being replaced there can be several `h1`
  values, and any one may match. A timestamp more than 5 seconds old is refused.
- **Answer.** DockB answers `200` within 5 seconds, once the change is stored. Paddle retries anything else, up to
  60 times over about 2 days when live.
- **Repeats and order.** The same event can arrive twice, and events can arrive out of order. The event id stops a
  repeat. A refund that arrives before its sale is kept, and applied when the sale arrives.

## 4. The mock

The mock is a small web application run as its own process, so that DockB reaches it over HTTP as it reaches
Paddle. It lives in `src/dockb/dev/paddle_mock/`, starts with `python -m dockb.dev.paddle_mock`, listens only on
`127.0.0.1`, and keeps its data in memory.

- It answers the two requests in §3, with Paddle's field names, id formats and errors.
- Its `checkout.url` leads to its own page, which shows the pack and price with **Pay**, **Decline** and **Cancel**
  buttons.
- **Pay** sends signed `transaction.paid` and `transaction.completed` webhooks. **Decline** and **Cancel** leave
  the transaction unpaid.
- It retries a webhook that DockB does not accept, up to 3 times, as the sandbox does.

A control page lists the transactions and can cause what is hard to cause with a real provider:

- a full or partial refund, a chargeback, or a reversed chargeback;
- a webhook sent twice, late, out of order, with a wrong signature or an old timestamp, or not sent at all;
- an API request answered with an error, a `429` or nothing.

Tests run the mock inside the test process and set the same behaviour from code, so they need no network.

A partial refund removes credits in proportion, rounded down in the writer's favour.

## 5. What the mock cannot show

These are checked in Paddle's sandbox, which needs an account but no approved website:

- how Paddle.js behaves in the browser and in the desktop app;
- whether PayPal is offered. Paddle's documentation does not say whether the sandbox has it;
- that DockB accepts Paddle's own webhooks, using its webhook simulator. They need a public address, so a tunnel
  is used, as in [`README_ngrok.md`](README_ngrok.md).

Whether Paddle allows credit packs is a question for Paddle (`README_billing.md` §5).

The mock can also drift from the real API. A test compares its answers with the
[OpenAPI description](https://github.com/PaddleHQ/paddle-openapi) that Paddle publishes, using a copy kept in the
repository. The full contents of `adjustment.updated` are taken from there.

## 6. Order of work

1. The credit ledger, the buffer and the welcome credits, with placeholder prices.
2. The mock: transactions, the checkout page and signed webhooks.
3. The Paddle client, the purchase route and the webhook route, tested against the mock.
4. Refunds, chargebacks and the daily check for missed payments.
5. Buying credits in the editor: the balance, the packs, the checkout page and the message shown when credits
   run out.
6. The sandbox checks in §5.

AI is not charged for in any of these steps. That waits for recorded usage and final prices, so AI keeps working
as it does now while this is built.
