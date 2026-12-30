# Billing and Credits

## Executive Summary

This document proposes how writers pay for DockB. DockB can count credits, the buffer and welcome credits, and
keeps nightly AI work off until a writer asks for it. Buying credits, and charging for AI, are not implemented
yet, so AI still costs a writer nothing. Writing in DockB is free. Only AI costs credits,
which are bought in packs as they are needed. There is no subscription, and no payment is ever taken
automatically. A new account gets 100 credits. A writer who runs out is told so and
may go slightly over at no charge; after that, AI stops until they buy more. Administrators use AI without paying.

DockB is sold worldwide from Australia, first by a sole trader and later by a company. A payment provider
acts as the legal seller, so that it handles sales tax in each buyer's country and DockB never sees card
details.

## 1. What is free and what costs credits

| Free | Costs credits |
|------|---------------|
| Writing, saving, import and export | Chat |
| Splitting text into sentences, which every save and import needs | Point-of-view analysis, on demand or nightly |
| Finding character names by simple matching | Speaker and pronoun attribution |
| Word notes, word frequency, spelling and grammar | Checks by a model on ambiguous names |
| | Indexing a book for search by meaning |
| | Analysing how characters speak, on demand or nightly |

The rule is that a job costs credits only if it calls a paid model. Language analysis with spaCy runs on DockB's
own server at very little cost, so it is free.

**Nothing that costs credits runs unless the writer has asked for it.** The work a model does after hours on
saved chapters has four settings on each document, all off by default: `nightly_attribution` for attribution,
pronouns and the check on ambiguous names, `nightly_pov_analysis`, `nightly_passage_index` for the index that
[search by meaning](src/dockb/services/README_passage_search.md) needs, and `nightly_voice_analysis` for
[character voice](src/dockb/services/README_voice.md).

Some jobs are charged by the word and others by the call; the charges are not decided yet. Point-of-view
analysis sends at most about 2,000 characters, or 350 words, in each call, so one pass over an 85,000-word
novel makes about 250 calls. The editor shows the charge before a job starts, and beside each nightly
setting. Final prices wait for the costs recorded by [`README_token_usage.md`](README_token_usage.md) §2. The
models and their measured costs are in [`README_model_costs.md`](src/dockb/services/README_model_costs.md);
work done after hours can cost half as much, so it could be charged at a lower rate.

## 2. Counting and buying credits

### Counting

A `credit_ledger` table in `dockb_app.db` is the only count of credits. Each row records a grant, a
purchase, a charge or a correction. A charge names the job, the quantity, whether that was words or calls,
and the credits, so a later price change does not alter past charges. Rows are never changed; a correction
is a new row. The ledger is separate from `model_usage`, which records the tokens OpenAI billed.

The charge is written after a job's call succeeds, so a failed one costs nothing. Credits are whole numbers, and
do not expire.

A charge takes what it can from the balance, and the rest from the buffer. Its row holds the two parts
separately, so the balance is the sum of the credits alone and a later purchase never pays for buffer that was
used. A charge never takes the balance below zero; only a refund can.

### Administrators

An administrator never pays. Their AI work is not blocked, even with no credits or a negative balance, and a charge
for it writes no ledger row and uses no buffer. `model_usage` still records the tokens. The role is read at every
check and every charge, so giving it or taking it away applies from the next one.

### The buffer

The buffer is a small number of credits that a writer may use after their own run out. It is free: nothing
is owed for it, and it is never billed or taken from a later purchase. DockB bears its cost so that work is
not cut off without warning.

- The writer is told when they enter the buffer and how much is left, and again near its end.
- It is checked before every call, not only at the start of a job, so a long job stops soon after the
  buffer runs out and keeps its finished results. Calls already running can exceed it slightly, and
  DockB bears the excess.
- Each purchase replaces it with 10% of the pack bought, rounded down and with nothing used, so buying small packs does not earn more of it.
- A new account has none until its first purchase, so its cost is known.

### When the buffer is used up

AI stops, nightly work included, until the writer buys more credits. Everything else continues.

A server-wide spending limit remains, because the buffer does not contain a fault or many accounts spending
at once.

### Credit packs

A pack is a one-time purchase that the writer chooses and confirms at checkout. DockB never
buys one for them and never charges a saved payment method. Its credits are added when the provider confirms
the payment. Credits belong to one account, work only in DockB, and cannot be transferred or exchanged for
money.

## 3. Welcome credits

- A new account gets 100 credits once its email address is confirmed, and needs no card.
- Each account and each address gets them once, including after the account is erased. Only a keyed hash of the
  address is kept to enforce this. The key comes from `DOCKB_SECRET_KEY`, so changing that lets an address of an
  erased account be used again.
- The server gives at most `DOCKB_WELCOME_CREDITS_PER_MONTH` in a calendar month (UTC), 10,000 by default, because
  one person can hold several addresses. A grant that would pass the limit is refused whole, and can be made
  the next month. `0` turns welcome credits off.
- Registration will grant them when an address is confirmed. Until it exists, an administrator who knows that the
  address is the writer's runs `dockb users grant-welcome-credits <username>`.

## 4. Free accounts

An account that never buys credits keeps working. No fee covers its storage, so the limit on stored
manuscripts in [`README_auth_scaling.md`](README_auth_scaling.md) §2 matters more, and free services have a
limit on how often they can be used.

## 5. Payment provider

The provider must accept an Australian sole trader, offer PayPal because customers are expected to be
comfortable with it, sell one-time credit packs, and be the legal seller. With PayPal alone, DockB
would be the seller and would have to handle sales tax in its customers' countries.

Published terms, checked in December 2026:

| | Paddle | Stripe Managed Payments | PayPal alone |
|---|---|---|---|
| PayPal | Yes, in supported countries and currencies | Not among the listed methods | Yes |
| Overseas sales tax | Paddle | Stripe | DockB |
| One-time purchases | Yes | Yes | Yes |
| Fee | 5% + US$0.50 per transaction | 3.5% on top of Stripe's processing fees | PayPal's fees |

Paddle is the first choice. Its help pages and its Master Services Agreement of 3 December 2026 settle these
points:

- Sole traders are accepted. They prove their identity but skip the business check. The website must be live
  and show the product, its prices, terms, a refund policy and a privacy policy.
- Prepaid credits and allowances appear in the agreement (clause 9.7), and credit top-ups appear in the
  documentation, although the list of prohibited products names "stored value".
- Text-based AI software is not among the prohibited products.
- Payouts are monthly, in Australian dollars to a bank account, once US$100 or its equivalent is due.
- Paddle can refund a buyer at its own discretion, and a disputed payment costs A$40 or US$20.
- Transferring the agreement to another business needs Paddle's written consent, which it may not
  unreasonably withhold (clause 18.3).

Usage is never billed after the fact. Clause 10.1(ii) forbids charging a buyer beyond the allowance
they bought unless they first agree to the price and terms in an additional transaction. A credit pack is
such a transaction, and the buffer charges nothing.

Before any payment code is built, Paddle confirms in writing:

1. that credit packs are not "stored value" under its rules;
2. that credits may be sold without a subscription and without an expiry date;
3. whether the account can move when the business becomes a company.

Paddle's fixed fee takes a large share of small payments: 15% of US$5, 10% of US$10 and 7.5% of US$20. The
smallest pack is therefore about US$10.

### Integration

The connection to Paddle, and the mock used until there is an account, are designed in
[`README_paddle_mock.md`](README_paddle_mock.md).

- Checkout is a page on DockB's site where Paddle's own script opens the payment window, so payment details go
  only to Paddle.
- Only signed webhooks add purchased credits. The page a buyer returns to does not, because anyone
  can open it.
- Each webhook's event id is stored, so that a repeated delivery changes nothing twice. A daily comparison
  with the provider finds missed ones.
- Purchases are stored under DockB's own account id with the provider's name and reference. Credits are held
  only by DockB, so the provider or the selling business can change without affecting them.
- A refund or a reversed payment removes the credits that purchase added. If some were already used, the
  balance goes negative, and AI stops until it is made up, even if some of the buffer is left.

### Adding Stripe later

Stripe is a later addition, and only Paddle is built first. The ledger and the buffer never refer to a
provider. Each provider has one adapter that starts a checkout and translates webhooks, and a writer can
use a different one for each purchase.

Paddle also accepts cards, so Stripe is not needed for customers who do not use PayPal. Reasons to add it
would be lower fees, or not depending on one provider.

## 6. In the code

### Tables

All are in `dockb_app.db`, and name the account by `users.id`.

| Table | Holds |
|-------|-------|
| `credit_ledger` | One row per welcome grant, purchase, charge or correction: the time, kind, job, unit (`word` or `call`), quantity, credits and, for a charge, the part that the balance did not cover (`buffer_credits`). The balance is the sum of the credits. |
| `credit_purchases` | One row per pack: the credits, the amount and currency, the provider's reference, and whether it is pending, paid or refunded. |
| `credit_buffers` | The size of each account's buffer and how much of it is used. |
| `welcome_credit_addresses` | A keyed hash of each email address that has had welcome credits. |
| `provider_events` | The id of each webhook already handled. |

Purchases outlive an erased account where tax law requires records to be kept.

A purchase and its ledger row are written in one transaction, and the provider's reference is unique, so a
repeated webhook cannot add the credits twice.

### Services

- `CreditService.require_available(account_id)` raises `CreditsExhaustedError` when the account cannot make
  another AI call. `CreditService.charge(account_id, job, quantity)` writes the ledger row, and
  `CreditService.add_purchased_credits` adds a pack and its buffer. The first two let an administrator work free.
- `WelcomeCreditService.grant(account_id, email)` gives the welcome credits, or says why it did not.
- One table of prices in the code, `PRICES`, gives each job its unit and its credits. A charge is rounded up to a
  whole credit, so every job costs at least one. Its prices are placeholders until §9 is answered, and nothing is
  charged by them yet.
- Nothing calls `require_available` or `charge` yet, so no account is blocked or charged. `openai_reply` and
  `openai_complete` will both call `require_available`, so that no AI call can miss the check. The service that runs
  the job will make the charge, because only it knows how many words were checked.
- After-hours jobs for a blocked account stay in `pending_model_work` and run once it has credits.

### Routes

| Route | Purpose |
|-------|---------|
| `GET /api/billing` | The balance, what is left of the buffer, the price of each job, and the packs on sale. |
| `GET /api/billing/history` | The writer's purchases and charges. |
| `POST /api/billing/credits` | Starts the purchase of a credit pack and returns the checkout page to open. |
| `POST /api/billing/webhooks/paddle` | Receives Paddle's events. It has no session, and refuses any request whose signature is wrong. |

An AI route answers `402 credits_exhausted` when the buffer is used up, and the editor offers a credit pack.

### Tests

They cover a charge that crosses from the balance into the buffer, the last call within the buffer and the
first beyond it, a purchase that resets the buffer, a failed call that costs nothing, a new account with no
buffer, an administrator who is neither blocked nor charged, nightly work that does not run until it is turned
on, a webhook delivered twice, one with a bad signature, a refund of used credits, and a purchase that lets AI
resume.

## 7. The business

These need an accountant or lawyer's answer before the first sale:

- **GST.** Registration is required when GST turnover reaches A$75,000. How sales through a provider that
  is the legal seller count towards it needs confirming.
- **Income tax.** The provider handles sales tax for buyers, not the seller's own tax returns.
- **Liability.** A sole trader is personally liable for the business's debts and claims, which affects how
  early the company is worth forming.
- **Terms, privacy and refunds.** They cover customers in many countries, and that manuscript text is sent
  to OpenAI. They must allow the agreement to pass to the later company.

## 8. Order of work

1. Written answers from the provider (§5). Only live sales wait for them.
2. Buying credit packs, built against a mock, in the order given in
   [`README_paddle_mock.md`](README_paddle_mock.md) §6. This does not depend on step 1.
3. Charging for AI jobs, once prices are set from recorded usage.
4. Registration, from [`README_auth_scaling.md`](README_auth_scaling.md) §2.

## 9. Open questions

- What each job costs, by the word or by the call.
- The size and price of the credit packs.
