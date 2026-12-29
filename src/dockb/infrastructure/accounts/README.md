# Accounts

## Executive Summary

This note describes the one SQLite file that holds everything DockB keeps about its accounts: the people and their
sign-ins, second factors and password resets, each writer's editor settings, accepted words, export
templates and contact details, what each account's AI calls used, its credits, and the AI work waiting for after hours. It is separate
from the graph database, which holds the manuscripts.

It is for anyone changing what is stored about an account. It lists every table, how an existing database is
brought up to date, and how secrets are kept: passwords, sign-ins, reset links and codes only as hashes, and
provider tokens and authenticator secrets encrypted. For the decisions behind it, see `README_auth.md` at the
repository root.

## Package Structure

```
infrastructure/accounts/
├── README.md               # This file
├── __init__.py
├── common.py               # usernames, timestamps, errors, TokenEncryptor
├── store.py                # AccountStore and the schema
├── model_usage.py          # what each OpenAI call used, and the list of purposes
├── sessions.py             # one row per sign-in
├── pov_analyses.py         # kept point-of-view analyses and ignored sentences
└── two_factor.py           # recovery tokens, challenges, email OTP, TOTP secret accessors
```

## The store

`AccountStore` (`src/dockb/infrastructure/accounts/store.py`) owns one `dockb_app.db`
file. Its location is the backend's owned markdown tree — `DOCKB_CHAPTERS_DIR`, resolved
by `resolve_document_base_dir` in `composition.py` and created (and git-initialised) when
missing — so all server-owned on-disk state sits in one place.

It is the stdlib `sqlite3` module, with no ORM, and every value is bound as a query
parameter. Each accessor opens a connection and closes it in a
`finally`. The first connection a store opens creates or migrates the database, and later ones only open it. `PRAGMA foreign_keys = ON` is set per connection, so hard-deleting a user
cascades to its OAuth links and app state; accounts are in practice soft-deleted, which
deliberately does not cascade.

The constructor takes `(base_dir, secret)` directly; nothing in the store reads the
environment, so every caller resolves its own configuration and a test can build a store
against a temporary directory without patching the process. The server passes the resolved
`DOCKB_CHAPTERS_DIR` and `DOCKB_SECRET_KEY`; the admin CLI resolves the same two values the
same way before constructing one.

The database uses write-ahead logging, so a read never waits for a write, or a write for a read. Two writes still
take turns, and one waits up to `_BUSY_TIMEOUT_SECONDS` for the other. Recent writes can be in `dockb_app.db-wal`
rather than in `dockb_app.db`, so a backup of a running server copies the database with SQLite's `.backup` command
and not as a file.

## Schema

The tables are declared in `_SCHEMA`, then brought up to `_SCHEMA_VERSION` by the migrations below.

### `users`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | TEXT | Internal UUID. Exists only as the `oauth_accounts` foreign key target. |
| `username` | TEXT | `UNIQUE`, and the identity used everywhere else. |
| `email` | TEXT | `UNIQUE` and nullable. CLI-supplied, or from a provider profile. |
| `display_name` | TEXT | User-facing name. |
| `avatar_url` | TEXT | Profile image URL. |
| `password_hash` | TEXT | Argon2id hash. `NULL` for an account that has only ever signed in through a provider. |
| `must_change_password` | INTEGER | Set when a generated temporary password is outstanding. |
| `blocked_at` | TEXT | When the account was blocked; `NULL` if it is not. |
| `last_login_at` | TEXT | Stamped by `record_login`. |
| `credentials_changed_at` | TEXT | Stamped by every credential or lifecycle change. |
| `deleted_at` | TEXT | Set by a soft delete. |
| `two_factor_method` | TEXT | `totp` or `email` when 2FA is enrolled. |
| `totp_secret` | BLOB | Encrypted TOTP secret; `NULL` for email 2FA or no 2FA. |
| `last_totp_step` | INTEGER | The newest TOTP time step the account used; that step and older ones are refused. |
| `is_admin` | INTEGER | Whether the account may read every account's token usage, and has its AI work free. Only the CLI changes it. |
| `created_at` | TEXT | `CURRENT_TIMESTAMP` default. |

Identity is the `username`, not the `id`: app state and the signed-in user carry it.
Every accessor normalizes it with `strip().lower()`, so `Brian`, `brian` and ` Brian ` are
one account.

`must_change_password` is what gates the UI after a first sign-in with a CLI-generated
password. `credentials_changed_at` is what ends sessions; it is
compared against a session's creation time, so `_now()` is a fixed-width
`isoformat(timespec="microseconds")` — a variable width would sort wrongly against
`CURRENT_TIMESTAMP`, which resolves only to the second.

`create_user` writes `email` as `NULL` when given none, and never `''`, because `''`
would collide with itself under the unique index.

### `oauth_accounts`

| Column | Type | Notes |
| --- | --- | --- |
| `provider` | TEXT | `google`, `github`, … |
| `provider_account_id` | TEXT | The provider's own account id. |
| `user_id` | TEXT | FK to `users.id`, `ON DELETE CASCADE`. |
| `token` | BLOB | The refresh token, Fernet-encrypted. |
| `expires_at` | TEXT | ISO-8601 expiry of that token. |

Composite primary key `(provider, provider_account_id)`. `upsert_provider_user` and
`link_provider_account` both write through an `ON CONFLICT … DO UPDATE`, so a repeat
login refreshes the profile and rotates the token in place. Rows are never merged across
providers: one provider account is one `users` row, and linking by email is deliberately
not done (`README_auth.md` §10).

`upsert_provider_user` refuses, before writing anything, when the reported address is
already held by a *different* account — the unique index would otherwise surface it as an
opaque `IntegrityError` halfway through the write. The same account repeating its own
address is fine.

## Migrations

`PRAGMA user_version`, an integer in the file header, records how far a database has been
taken, so there is no second bookkeeping table. A database that did not exist is stamped at
the current version after `_SCHEMA`; an existing one is stepped through `_MIGRATIONS`.

Each step stamps its version only after it succeeds, so a step failing halfway leaves the
file at the previous version and the retry finishes the job rather than failing on a
duplicate column.

Version 2 added the credential, blocking and deletion columns. It had to resolve the
addresses that the new unique index refuses first, because a password account can have
no address and a provider can report one address twice: blanks become `NULL`, and
among duplicates the earliest row keeps the address and the rest are nulled. That silently
loses an unverified address, so each affected account is logged by username for the
operator to re-supply through the CLI.

The unique email index is a named statement rather than an inline `UNIQUE` on the column,
because SQLite cannot add a constraint with `ALTER TABLE`. It cannot live in `_SCHEMA`
either — that runs before the migration, so it would be attempted before the duplicates it
refuses are gone.

Version 3 added `document_glossary` for accepted proofreading words. The `IF NOT EXISTS` in the
migration keeps it idempotent even though `_SCHEMA` also declares the table.

Version 4 added `app_state.proofreading_language`, the language the writer last chose in the
editor's settings. The migration checks `PRAGMA table_info` before the `ALTER`, because `_SCHEMA`
runs first and already creates the column when the whole `app_state` table was missing.

Version 5 added the 2FA columns to `users` and the `password_reset_tokens`, `login_challenges`
and `email_otps` tables. It follows the same `PRAGMA table_info` check as version 4 so a fresh
database does not try to add columns that `_SCHEMA` already declared.

Version 6 added `app_state.chapter_list_fields`, and version 7 `app_state.raw_markdown_enabled`,
each with the same `PRAGMA table_info` check.

Version 8 added `pending_model_work`, with `IF NOT EXISTS` as in version 3, and version 9
`app_state.after_hours_start` and `app_state.time_zone`, with the `PRAGMA table_info` check.
Version 10 added `app_state.editor_font`, and version 11 `app_state.editor_font_size`, each with
the same check. Version 12 added `pov_analyses`, and version 13
`ignored_pov_sentences`, both with `IF NOT EXISTS`. Version 14 rebuilt `pending_model_work` to accept
`chapter_pov`, because SQLite cannot alter a `CHECK`. Version 15 added `app_state.dialogue_quotes`, with
the `PRAGMA table_info` check. Version 16 added `export_templates`, `contact_details` and
`last_export_templates`, with `IF NOT EXISTS`.
Version 17 gave each stored export template one line spacing, its body text's.
Version 18 added `model_usage` and its indexes, with `IF NOT EXISTS`, and version 19
`users.is_admin`, with the `PRAGMA table_info` check. Version 20 added `sessions`, with `IF NOT EXISTS`, and
version 21 `users.last_totp_step`, with the `PRAGMA table_info` check. Version 22 rebuilt
`pending_model_work` again, to accept `chapter_retry`. Version 23 added `credit_ledger` and
`credit_buffers`, and version 24 `welcome_credit_addresses` and the indexes for welcome credits, all with
`IF NOT EXISTS`. Version 25 rebuilt `pending_model_work` to accept `chapter_passages`.

### `app_state`

| Column | Type | Notes |
| --- | --- | --- |
| `username` | TEXT | Primary key, and FK to `users.username`, `ON DELETE CASCADE`. |
| `last_document_id` | TEXT | The document the editor last had open. |
| `panel_widths` | TEXT | Free-form JSON object, opaque to the backend. |
| `edit_mode` | TEXT | Open string. |
| `proofreading_language` | TEXT | The LanguageTool code the writer last chose, or `NULL`. |
| `chapter_list_fields` | TEXT | JSON list of what the chapter list shows after a title (`"pov"`, `"word_count"`), or `NULL` before the writer first chooses. |
| `raw_markdown_enabled` | TEXT | JSON boolean: whether the writer has enabled raw markdown mode in Settings, or `NULL` before the first choice. |
| `after_hours_start` | TEXT | `HH:MM`, 24-hour: when the writer's waiting model work may start each day, or `NULL` for 22:00. |
| `time_zone` | TEXT | IANA name the start is read in, as the editor reports it, or `NULL` for the server's zone. |
| `editor_font` | TEXT | The font WYSIWYG text is shown in (`courier`, `andrea-typed`, `victoria`, `splendid`, `monospace`, `jmh-typewriter`, `alte-haas-grotesk`, `liberation-sans` or `latin-modern-sans`), or `NULL` for Andrea Typed. |
| `editor_font_size` | INTEGER | The size of the editor's text in pixels, 8 to 72, or `NULL` for 18. |
| `dialogue_quotes` | TEXT | The kind of quote a new document puts its dialogue in (`double` or `single`), or `NULL` for double. |
| `updated_at` | TEXT | `CURRENT_TIMESTAMP` default. |

`set_app_state` writes only the fields it is given — the ones in `APP_STATE_FIELDS` — and
leaves the rest as stored, because the editor saves one field at a time; a field given as
`None` is cleared. The keys become column names, so any other key raises `ValueError`
instead of reaching the SQL. `PUT /api/app/state` refuses a start or zone that
`services/after_hours.py` cannot read, with 422, and changing either wakes the after-hours scheduler so
waiting work is judged by the new time; a value that is unreadable anyway, from an older zone database,
falls back to the default. `set_proofreading_language` writes only its own column — first inserting the
row when absent — so saving the editor state afterwards cannot erase the writer's language,
and choosing a language cannot disturb the rest of the state.

### `export_templates`, `contact_details` and `last_export_templates`

These hold what [`README_export.md`](../../../../README_export.md) says is kept per account. They are keyed
by `users.id`, the id that also owns documents, and cascade with it.

- `export_templates` has `name` as typed and `name_key`, its case-folded form, which is unique within the
  account. `settings` is JSON that the store does not read.
- `contact_details` is one row per account and is separate from `users.email`, the sign-in address.
- `last_export_templates` cascades with its template. The built-in template has no row to refer to, so a
  document last exported with it has none here either.

### `document_glossary`

| Column | Type | Notes |
| --- | --- | --- |
| `username` | TEXT | Part of the primary key, and FK to `users.username`, `ON DELETE CASCADE`. |
| `document_id` | TEXT | Part of the primary key; the document whose text accepts the word. |
| `word` | TEXT | An accepted spelling, stored as the writer entered it. |

Primary key `(username, document_id, word)`, so one account's glossary cannot leak into another's
document. `get_glossary` returns the rows in case-insensitive order; `set_glossary` deletes the
document's rows and inserts the replacement set in one transaction. The service normalizes blanks
and case-insensitive duplicates before calling the store. Deleting an account cascades its
glossary rows away with its `users` row.

### `pending_model_work`

| Column | Type | Notes |
| --- | --- | --- |
| `key` | TEXT | Primary key: the chapter the job belongs to, after `pov:` for a `chapter_pov`, `retry:` for a `chapter_retry` and `passages:` for a `chapter_passages`, because one chapter can have them all waiting. |
| `kind` | TEXT | `chapter_attribution` (the saved chapter's speaker pass), `chapter_pov` (its point-of-view analysis), `chapter_retry` (the paragraphs an analysis the writer asked for did not finish), `chapter_passages` (its index for search by meaning) or `document_judge` (a changed character's mention judge); any other value is refused by a `CHECK`. |
| `owner` | TEXT | The account id the job runs for. |
| `document_id` | TEXT | The document a `document_judge` judges; `NULL` otherwise. |
| `saved_at` | TEXT | ISO-8601 UTC time of the chapter's last save, or of the unfinished analysis for a `chapter_retry`, which decides the after-hours run the job waits for. |

The model work waiting for after hours (`services/attribution_scheduler.py`), so a restart keeps a
day's saves. `owner` has no foreign key, because a write that failed on it would fail the save
that caused it. A row is removed when its job has finished or failed.

### `pov_analyses`

| Column | Type | Notes |
| --- | --- | --- |
| `chapter_id` | TEXT | Part of the primary key: the chapter the paragraph is in. |
| `judged_by` | TEXT | Part of the primary key: the rules the model judged by, opaque here. |
| `text` | TEXT | Part of the primary key: the paragraph's whole text. |
| `problems` | TEXT | JSON list of the problems found, with their offsets in `text`; empty when there were none. |
| `analysed_at` | TEXT | ISO-8601 UTC time of the model's answer. |
| `seen_at` | TEXT | ISO-8601 UTC time the analysis was last shown, which decides when it expires. |

A cache of the model's point-of-view answers, so that text is not paid for twice. The service that
reads it checks who owns the chapter, so a row names no account. `src/dockb/services/README.md`
(Point-of-view analysis) says when a row is used and when it goes.

### `ignored_pov_sentences`

| Column | Type | Notes |
| --- | --- | --- |
| `chapter_id` | TEXT | Part of the primary key: the chapter the sentence is in. |
| `sentence` | TEXT | Part of the primary key: the sentence word for word. |
| `ignored_at` | TEXT | ISO-8601 UTC time the writer chose to ignore it. |

The sentences whose point-of-view problems the writer does not want to see. Unlike `pov_analyses`,
this is not a cache: a row goes only when the writer takes it back or the chapter is deleted.

### `model_usage`

One row per OpenAI call, whose columns and purposes are in
[`README_token_usage.md`](../../../../README_token_usage.md) §2. `account_id` is `users.id` without a foreign key,
so that erasing an account does not change past totals. `purpose` has no `CHECK`, because SQLite cannot alter one
when a purpose is added; `UsagePurpose` is the list.
`sum_model_usage` adds the rows up for the reports, by quarter-hour at the finest, so that a report does not load
every call.

### `credit_ledger`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | INTEGER | Primary key. |
| `occurred_at` | INTEGER | UTC milliseconds since the epoch. |
| `account_id` | TEXT | `users.id` without a foreign key, so that erasing an account keeps the record of its payments. |
| `kind` | TEXT | From `LedgerKind`; no `CHECK`, because SQLite cannot alter one when a kind is added. |
| `job`, `unit`, `quantity` | TEXT, TEXT, INTEGER | What a charge was for; `NULL` for any other kind. |
| `credits` | INTEGER | Added to the balance, so a charge's are negative. |
| `buffer_credits` | INTEGER | The part of a charge that the balance did not cover. |

An account's balance is the sum of `credits`. No accessor changes or deletes a row, so the record of what a writer
paid and spent can be trusted. `add_credit_charge` reads the balance and writes its row inside one `BEGIN IMMEDIATE`
transaction, so two charges made at once cannot both spend the same credits.

### `credit_buffers`

| Column | Type | Notes |
| --- | --- | --- |
| `account_id` | TEXT | Primary key; `users.id`, as in `credit_ledger`. |
| `size` | INTEGER | The credits the last purchase allowed. |
| `used` | INTEGER | The credits taken since. It can pass `size`, because calls already running are not stopped. |

An account that has bought nothing has no row, and no buffer. [`README_billing.md`](../../../../README_billing.md) §2
says what the buffer is for.

### `welcome_credit_addresses`

`address_hash`, the primary key, is an HMAC-SHA256 hex digest of an email address that has had welcome credits.
The table holds nothing else and names no account, so a row can outlive the account without saying whose it was.
`add_welcome_credits` checks the address, the account and the month's total, and writes both rows, inside one
`BEGIN IMMEDIATE` transaction.

### `sessions`

| Column | Type | Notes |
| --- | --- | --- |
| `id_hash` | TEXT | Primary key; SHA-256 hex of the session id, never the id itself. |
| `user_id` | TEXT | FK to `users.id`, `ON DELETE CASCADE`. The id does not change when a username does. |
| `created_at` | TEXT | Compared with `users.credentials_changed_at` to end sessions older than a credential change. |
| `last_seen_at` | TEXT | When the cookie was last issued or refreshed. |
| `expires_at` | TEXT | The absolute limit, 30 days after `created_at`. |

`last_seen_at` is written on refresh rather than on every request, so that reads do not become writes. A
row whose `last_seen_at` is a whole cookie lifetime ago has no working cookie left, so it is deleted with
the expired ones, at startup and at each sign-in.

### `password_reset_tokens`

| Column | Type | Notes |
| --- | --- | --- |
| `token_hash` | TEXT | Primary key; SHA-256 hex of the URL token, never the token itself. |
| `username` | TEXT | FK to `users.username`, `ON DELETE CASCADE`. |
| `expires_at` | TEXT | Fixed-width UTC expiry, 24 hours after issue. |
| `created_at` | TEXT | Issue time. |

A new reset token replaces any earlier one for the same user. `consume_password_reset` deletes
the row whether it succeeds or not, so a link works at most once.

### `login_challenges`

| Column | Type | Notes |
| --- | --- | --- |
| `token_hash` | TEXT | Primary key; SHA-256 hex of the challenge token. |
| `username` | TEXT | FK to `users.username`, `ON DELETE CASCADE`. |
| `method` | TEXT | `totp` or `email`. |
| `expires_at` | TEXT | Fixed-width UTC expiry. |
| `created_at` | TEXT | Issue time. |

A password sign-in that needs a second factor issues one of these instead of a session. A new
challenge replaces any earlier one for the user, and consuming a token deletes it.

### `email_otps`

| Column | Type | Notes |
| --- | --- | --- |
| `username` | TEXT | Primary key and FK to `users.username`, `ON DELETE CASCADE`. |
| `code_hash` | TEXT | SHA-256 hex of the six-digit code. |
| `expires_at` | TEXT | Fixed-width UTC expiry, five minutes after issue. |
| `attempts` | INTEGER | Wrong-code count, reset when a new code is issued. |
| `created_at` | TEXT | Issue time. |

`verify_email_otp` compares hashes in constant time, deletes a correct or expired code, and
deletes the row after five wrong attempts.

## Account lifecycle

The password-login work adds the store's half of a lifecycle that `README_auth.md` §7
specifies; the other half — hashing, verification, sessions — is in `AuthService`, not here.

- `create_user(username, …)` — insert a CLI-created account, `UNIQUE` violations on
  `username` and `email` raised as `UsernameTakenError` and `EmailTakenError`.
- `get_credentials(username)` — the hash, `must_change_password`, `blocked_at` and
  `deleted_at` needed to decide whether a sign-in may proceed. Kept apart from
  `get_user` so the lifecycle state cannot be read from a listing.
- `set_password_hash`, `record_login`, `block_user`, `unblock_user`,
  `soft_delete_user` — each writes its own complete `UPDATE` and raises
  `UnknownUserError` when no row matched, so a mistyped username in the CLI is reported
  rather than silently doing nothing.
- `set_admin(username, is_admin)` — gives or takes the admin role. It does not stamp `credentials_changed_at`,
  because the role is read on every request.
- `is_admin_account(account_id)` — whether an account holds the role, by `users.id`, which is how the credit tables
  name accounts.
- `list_users()` — every account without hashes or ids.
- `set_two_factor` / `get_two_factor_state` — write and read the single enrolled method,
  encrypting or decrypting a TOTP secret around the database row.
- `claim_totp_step` — accepts a TOTP time step only when it is newer than the last, in one statement, so a code
  sent twice at once is accepted once.
- `issue_password_reset` / `is_password_reset_valid` / `consume_password_reset` — hashed, single-use reset tokens.
  The check comes before the slow password hash, so an invented token costs little.
- `issue_login_challenge` / `consume_login_challenge` — hashed, single-use 2FA challenges.
- `issue_email_otp` / `verify_email_otp` — hashed email codes with an attempt limit.
- `clear_pending_sign_ins` — removes reset tokens, login challenges and email codes but keeps 2FA;
  a password reset uses it.
- `clear_two_factor` — removes 2FA and every pending recovery/challenge row and stamps
  `credentials_changed_at`, ending the account's session. `end_sessions=False` skips the stamp,
  for the account holder removing their own 2FA with a valid code.

`unblock_user` deliberately does not stamp `credentials_changed_at`: blocking already
evicted the account's sessions, so there is nothing left to invalidate.

## Token encryption

`TokenEncryptor` encrypts refresh tokens at rest with a Fernet key derived by SHA-256
from the server secret (`DOCKB_SECRET_KEY`). `oauth_accounts.token` is therefore never
plaintext, and this store is a credential store and is treated as one.

- `encrypt(token) -> bytes`
- `decrypt(ciphertext) -> str` — raises `InvalidToken` on failure.
- `try_decrypt(ciphertext) -> str | None` — None when the key does not match, which is
  what happens after `DOCKB_SECRET_KEY` is rotated: existing rows can no longer be read.

`get_provider_account` decrypts on the way out, so a plaintext token is only ever in
memory at the point of use.

The TOTP secret uses a second `TokenEncryptor` built from `dockb-two-factor-totp:<secret>`, so
the same underlying `DOCKB_SECRET_KEY` yields a different Fernet key and an OAuth token row
cannot be decrypted as a TOTP secret or the reverse.

## Moving off SQLite

The store is small, local, and single-process, which is why it is `sqlite3` rather than
an ORM. Postgres later means re-implementing `AccountStore` against a new driver; the
interface and the route call sites in `controllers/auth.py` and `controllers/app_state.py`
do not change.
