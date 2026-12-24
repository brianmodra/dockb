# Authentication for Hundreds of Users

## Executive Summary

This document proposes how DockB keeps people signed in across a server restart, serves hundreds of
accounts, and lets people register themselves. None of it is implemented yet; `README_auth.md` describes the behaviour in force.

Sessions move from memory to the SQLite account store. People register by confirming an email address
and then choosing a username and password. Because anyone can then hold an account, each account also
gets limits on paid model use and storage. Argon2id passwords, the signed cookie and two-factor
authentication stay as they are.

## 1. Sessions that survive a restart

The session cookie is signed with a key derived from `DOCKB_SECRET_KEY`, so its signature stays
valid across a restart. The restart ends the login because the live session ids are held in memory
by `SessionManager`.

A `sessions` table in `dockb_app.db` holds one row per sign-in:

| Column | Purpose |
|--------|---------|
| `id_hash` | Primary key. A hash of the session id, so a stolen database yields no usable session. |
| `user_id` | The account's internal `users.id`, which does not change when a username does. |
| `created_at` | Compared with `users.credentials_changed_at` to end sessions older than a credential change. |
| `last_seen_at` | When the session was last refreshed. |
| `expires_at` | The absolute limit, after which a refresh is refused. |

- `resolve_cookie` accepts a cookie only when its session has a live row.
- Signing out deletes that row and leaves the account's other devices signed in.
- Blocking, deletion and password resets keep working through `credentials_changed_at`.
- `last_seen_at` is written on refresh rather than on every request, so reads do not become writes.
- Expired rows are deleted at startup and when an account signs in.
- `DOCKB_SESSION_TTL_MINUTES` remains the idle limit. The proposed absolute limit is 30 days.

The newest TOTP time step each account has used is also stored in the database. Held only in memory,
it is forgotten on a restart, and a code could then be used a second time while it is still valid.

## 2. Changes for hundreds of users

### Account store

`AccountStore._connect` runs the schema script and the migration check each time it opens a
connection, and a gated manuscript request opens several. The schema and migrations run once at
startup instead. Write-ahead logging lets reads continue during a write, and a busy timeout makes
competing writers wait rather than fail.

### Password hashing

Each Argon2id check uses 46 MiB. A limit on simultaneous checks bounds the memory that a burst of
sign-ins can take.

### Throttling

`LoginThrottle` counts failures per username and per IP address.

- People behind one office address share its counter, so the address limit is looser than the
  username limit.
- A successful login clears the username's counter but not the address's. Otherwise anyone holding
  one valid account could keep resetting the limit while guessing other passwords.
- A deployment behind a proxy names the proxies it trusts explicitly. Without the correct client
  address, every user appears to share the proxy's.

### Administration

- "Sign out everywhere" deletes all of an account's sessions.
- An admin role, granted only from the CLI, opens a page that reports token usage. The design is in
  [`README_token_usage.md`](README_token_usage.md).
- The admin CLI keeps creating accounts, and remains the only way to do so while registration is
  closed.

## 3. Self-registration

### Turning it on

`DOCKB_REGISTRATION` is `closed` or `open`, and defaults to `closed`, so a private installation does
not start accepting strangers because a setting was missed. Registration also needs SMTP; without it
the routes answer `503 email_unavailable`.

The setting covers OAuth as well. `AuthService.complete_login` creates an account for any Google or
GitHub user who completes a sign-in when that provider is configured. While registration is closed, a
provider sign-in must reach an existing account or be refused.

### Flow

1. The visitor enters an email address, which the editor posts to `POST /api/auth/register`.
2. The server answers `202` with the same message for every address, and sends the mail afterwards. A
   new address receives a single-use link that lasts 24 hours. An address that already has an
   account receives a note saying so, with directions for resetting the password.
3. The link opens `/editor/?register=<token>`, where the visitor chooses a username and password.
4. `POST /api/auth/register/confirm` checks the token, creates the account and signs the visitor in.

The username and password come after the link for two reasons. Nobody can reserve a username or set a
password for an address they do not control, and only someone with a valid link can test whether a
username is taken.

### Storage

A `pending_registrations` table holds the token's hash, the email address and the expiry. A new
request for an address replaces the earlier one. No `users` row exists until the link is confirmed, so
abandoned registrations leave no accounts behind.

`users` gains `email_verified_at`. It is set by a confirmed registration, and stays empty for
addresses that an administrator supplied. Accounts are still never merged by email address.

### Abuse

- Registration mail uses the existing limits per recipient and per caller, plus a daily limit for the
  whole server that protects the sender's reputation.
- A CAPTCHA is added if automated registrations appear. The email step is the first barrier.
- Usernames that suggest authority, such as `admin` and `support`, are reserved.
- New passwords are checked against a list of commonly used ones, as well as for length.

### Limits per account

Every account's model calls are paid for with the server's one `OPENAI_API_KEY`, and `log_usage`
records tokens without naming the account or refusing anything. One registered stranger could
therefore spend without limit. [`README_token_usage.md`](README_token_usage.md) §2 records every call
against its account. Before registration opens, each account needs:

- a credit balance that every paid job is charged to, as described in [`README_billing.md`](README_billing.md);
- a server-wide spending limit that pauses model features and leaves writing available;
- a limit on stored manuscripts, because an upload is limited to 64 MiB but the number of uploads is
  not.

The CLI can change these limits for one account.

### Closing an account

People who can join without an administrator can also leave without one. An account holder can export
their manuscripts and then delete the account after entering their password. Unlike the CLI's soft
delete, this erases the account row, manuscripts, graph data and git history after a grace period.

## 4. Limits outside authentication

- **Neo4j:** Python's work on each chapter limits how many people one server process serves.
  `src/dockb/infrastructure/neo4j/README.md` describes the load test that measures it.
- **Notifications:** all accounts share one `SessionContext` in `controllers/notifications.py`.
  Nothing in `src` adds a notification to it today. The queue must be per account before anything
  does, or one user's request could collect a notification meant for another.

## 5. What stays the same

- **No JWTs.** Access must end as soon as an account is blocked, which needs a database check on each
  request, so a self-contained token saves nothing.
- **No Redis or Postgres.** SQLite is sufficient while DockB runs as one process on one machine.
  Running several server processes would reopen this, because the throttles, pending OAuth logins
  and document locks are also held in memory.

## 6. Order of work

1. Persistent sessions and the stored TOTP step.
2. Account store connections, the hashing limit and throttling.
3. One unit of work per operation, from section 1 of the Neo4j plan, because simultaneous saves can
   otherwise lose changes.
4. Usage recording, from `README_token_usage.md` §2, and then limits per account.
5. Registration, including the check on OAuth sign-ins.
6. Closing an account, and "sign out everywhere".

Registration stays `closed` on a public server until all six are done. `README_auth.md` §7 describes
accounts as created only by an administrator, and changes when registration is built.

DockB is free to write in, and AI is paid for with credits. A new account's welcome credits, and what happens
when they run out, are in [`README_billing.md`](README_billing.md).
