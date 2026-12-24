# Authentication and Accounts

## Executive Summary

This document explains who may use DockB and where each account lives. An administrator creates
accounts from the command line with a temporary password; the editor signs in with that password,
lets a writer replace it, and offers a 24-hour email reset link if it is forgotten. A writer may
add one second factor, either TOTP or a five-minute email code. The backend owns the session cookie,
and the account store keeps users, encrypted provider tokens, recovery state, and each writer's
editor state in one SQLite database. The backend also has OAuth routes, but the editor's sign-in
gate is password-only.

The document records both the decisions and the rules the code implements: no local mode, enforced
first-use password change, per-account manuscript ownership, soft delete, blocking, recovery and
2FA, and both ways to end a session. It points to the schema note in
`src/dockb/infrastructure/accounts/README.md`, the session note in
`src/dockb/infrastructure/session/README.md`, and the HTTP contract in
`src/dockb/controllers/README_API.md` for the mechanics.

## 1. Context and constraints

- The backend owns the knowledge graph (Neo4j), the markdown file tree, and git. Accounts and
  sessions are none of those: they are simple, transactional rows, so they get a **relational**
  database rather than the graph.
- The editor is a thin client. It never sees services, repositories, the filesystem, or — by this
  design — the provider's tokens. It authenticates to the backend and that is all.
- Mobile (iOS/Android) is a real future requirement, so an account model must exist now rather than
  being bolted on later; the flow below does not presume a browser shell and works for any client.
- OAuth login is implemented. The backend's own session is a **signed HttpOnly cookie**
  (`dockb_session`, issued by `SessionSigner`); the in-memory `SessionManager`
  (`src/dockb/infrastructure/session/session_manager.py`) keeps a live `SessionContext` per
  account while the process runs, so a backend restart invalidates login — the user signs in again.
  The earlier `TokenValidator` scaffolding is superseded by the signed cookie.

## 2. Decision: backend is the confidential OAuth client (decided)

The OAuth flow is **Authorization Code + PKCE** (RFC 8252, "OAuth 2.0 for Native Apps"):

1. The editor opens the system browser to the provider's consent page. It never handles the code.
2. The provider redirects to `http://localhost:<port>/callback` served by **FastAPI**.
3. The backend exchanges the code for tokens using the provider client secret, saves the refresh
   token (encrypted), resolves the account, and mints **its own session** (HttpOnly cookie) that the
   editor presents on every subsequent API call.
4. On each request the controllers receive the session context for that account and serve that
   user; they do not re-contact the provider.

The alternative — the editor holding a public-client token — loses: refresh tokens would sit in
the editor's storage (a worse thin client), and the backend could not control session expiry.
Rejected for exactly that reason.

Consequences:

- The provider's access/refresh tokens exist only inside the backend.
- FastAPI needs the loopback callback path; the editor only needs to open a URL.
- `SessionManager` keeps per-account `SessionContext`s in memory, so token validation happens at
  login, not per request.

## 3. Decision: accounts and state live in SQLite (decided)

The relational store is **SQLite via the Python standard library `sqlite3`** (no ORM), its file
`dockb_app.db` **beside the backend's owned directory** — the chapters directory resolved by
`resolve_document_base_dir` in `composition.py`. That base is `DOCKB_CHAPTERS_DIR`, defaulting to
`cwd`/`dockb_chapters_dir` when unset, and is created when missing; each account's directory below
it is git-initialized by `DocumentStore`, so a commit cannot span accounts. This keeps all
server-owned on-disk state in one place, with zero-ops on a single machine. Foreign keys are
enforced (`PRAGMA foreign_keys=ON`), so deleting a user cascades to its OAuth links and app state.

The store's core tables (`src/dockb/infrastructure/accounts/store.py` owns the exact schema) are
`users`, `oauth_accounts` (per provider account, holding the encrypted refresh `token` and its
`expires_at`), `app_state` (per user, holding the editor state the UI record keeps open and
the proofreading language the writer last chose), `document_glossary`, and `pending_model_work` (the model work
waiting for after hours). Schema version 5 adds
2FA columns to `users` and three credential-state tables in
`src/dockb/infrastructure/accounts/two_factor.py`: `password_reset_tokens`, `login_challenges`,
and `email_otps`. Reset tokens, login challenges, and one-time codes are stored only as hashes;
TOTP secrets are encrypted at rest.
User identity is the unique `users.username` column everywhere: sessions, cookies, and app state
carry the username — the account's own for a password login, the OAuth profile username otherwise.
`users` keeps an internal UUID `id` only for the `oauth_accounts` foreign key; `app_state` and the
public store accessors are keyed by `username`.

The refresh-token `token` column is encrypted with Fernet under a key derived from the server
secret (`DOCKB_SECRET_KEY`), so the store doubles as a credential store and is treated as one.
Moving to Postgres later means re-implementing the small `AccountStore` against a new driver; the
store interface and route-controller call sites do not change.

## 4. Security properties (decided)

- **OAuth `state` and PKCE.** The authorization request carries both; the callback verifies them,
  so logins cannot be CSRF'd or the code swapped.
- **Refresh tokens encrypted at rest.** The `token` column is encrypted with a key derived from a
  server secret (e.g. `cryptography` Fernet) — never plaintext. This is a credential store and is
  treated as one.
- **Episode secrets, not repo secrets.** Provider client id/secret come from environment
  variables/`.env` only, never committed.
- **HttpOnly, Secure session cookie.** The backend's own session is not readable by JS; the editor
  holds no provider credential that could leak. `Secure` keeps it off plain-http connections to
  anywhere but this machine — browsers still send it to `http://localhost` and `http://127.0.0.1` —
  so a deployment reached over a network must serve https. It is scoped to `/api`, so it is sent to the manuscript
  routes that authenticate it and to nothing else the server serves, including `/editor` and
  `/callback`.
- **Same-origin editor.** The renderer is served by the backend rather than loaded from `file://`,
  so no cross-site cookie is needed and no CORS grant is issued. This is what keeps the `null`
  origin — which every `file://` page sends — from reading the API.
- **Loopback callback scoped.** The OAuth client for the desktop app registers only the loopback
  redirect URI, so the code cannot be intercepted by a third origin.
- **Recovery secrets are not stored raw.** Password-reset tokens, 2FA login challenges, and email
  one-time codes are stored only as domain-separated hashes, expire on their own clocks (24 hours,
  5 minutes, and 5 minutes), and are single-use or attempt-limited. TOTP secrets are encrypted with
  a domain-separated key derived from `DOCKB_SECRET_KEY`. Completing a reset clears the account's
  pending challenges and codes but keeps its second factor.

## 5. Providers (decided initially)

Google and GitHub, configured by environment variables:

- `OAUTH_GOOGLE_CLIENT_ID`, `OAUTH_GOOGLE_CLIENT_SECRET`
- `OAUTH_GITHUB_CLIENT_ID`, `OAUTH_GITHUB_CLIENT_SECRET`
- `OAUTH_CALLBACK_PORT` (the loopback port for the login redirect)
- `DOCKB_SECRET_KEY` (server secret; derives the Fernet key that encrypts refresh tokens and TOTP
  secrets, the session-cookie signer key, and the password pepper). **Required** — there is no
  ephemeral fallback (see §6).
- `DOCKB_SESSION_TTL_MINUTES` (session cookie lifetime, default 60)

Email delivery for password resets and email one-time codes is configured separately:

- `DOCKB_SMTP_HOST`, `DOCKB_SMTP_PORT` (default `587`), `DOCKB_SMTP_USERNAME`,
  `DOCKB_SMTP_PASSWORD`, `DOCKB_SMTP_USE_TLS` (default true).
- `DOCKB_EMAIL_FROM` (sender address). Delivery is disabled until this and `DOCKB_SMTP_HOST` are
  set; routes that need email then answer `503 email_unavailable`.
- `DOCKB_PUBLIC_URL` (origin placed in absolute reset links, default `http://localhost:8000`).

Configuring a provider is adding its env pair; the flow code is provider-agnostic apart from
the consent URL and the token exchange profile.

## 6. Decision: there is no local mode — every user signs in (decided)

**Every user authenticates with a username and password. There is no mode in which a
request is served without a login.** `DOCKB_LOCAL_MODE` does not exist and local mode is
gone, not deferred.

This reverses the previous decision, which made local mode opt-in via
`DOCKB_LOCAL_MODE=true`. The reason for dropping it is that opting in was the wrong shape
of control. A local-mode flag is an authentication bypass that ships *enabled or disabled
by an environment variable*, so its safety depends on an operator knowing it exists, and
the failure is silent: a deployment that sets it serves every request as the OS user with
no error anywhere. Nothing in the product needs that bypass — the accounts, the
lifecycle and the password flow all work for one user or fifty — so the mode was removed
rather than made safe. Requiring a login unconditionally is the version with no
misconfiguration that opens it.

The consequences, all deliberate:

- `requires_login` is always true. The `/api/auth/config` contract keeps the field, because
  the editor branches on it, but it is no longer a variable the deployment sets.
- `AuthService.local_username`, `AuthService.ensure_local_user` and
  `AccountStore.get_or_create_local_user` are removed. They existed only to serve the OS
  user without a login, and keeping them would leave code implying a path that is not
  supported.
- `get_current_user` has no fall-through. There is no branch in which a missing cookie
  resolves to an identity.
- `DOCKB_SECRET_KEY` is **required**, with no ephemeral fallback. This follows from the
  removal rather than being decided alongside it: with no local mode, the secret signs
  session cookies, encrypts refresh tokens and TOTP secrets, *and* peppers password hashes, so a
  key generated per process would invalidate sessions, tokens, second factors and every password
  on every restart. The server refuses to start without it, rather than substituting one.
- **Nobody can sign in until an account exists**, so the first account comes from the CLI,
  under the same admin-only rule as every other account (§7). A fresh install therefore
  presents a sign-in that no one can pass until an administrator runs `dockb users create`
  on the host. This is the accepted cost of not having a bypass.
- The built Electron shell loads the renderer from the **backend**, at `/editor/`, so the
  editor is same-origin with `/api`. That is what lets the `SameSite=Strict` session cookie
  reach the gated routes: a `file://` renderer talking to `http://localhost:8000` is a
  cross-site request, and browsers withhold a `Strict` cookie on those. It also means the
  app needs **no CORS middleware**, which is the stronger half of the win — a grant for
  the `null` origin a `file://` page sends, with credentials, let any local file read the
  API as the signed-in user. The Vite dev server needs none either, because its `/api`
  proxy is same-origin to the browser. See
  `src/dockb/controllers/README_API.md` § The editor shell and `src/dockb/editor_shell.py`.

This also removes the precondition on `README_mcp_auth.md`: its public listener needed
login to be unconditionally required before it opened, and that is now true of the
baseline rather than of pending work.


## 7. Decision: account lifecycle is admin-CLI only (decided)

Accounts are created by an admin-only command-line tool. There is no self-registration and no email
verification. A writer who already has an account can recover a forgotten password over HTTP: the
server emails a single-use, 24-hour link to the account's stored address. That keeps account
creation in the CLI while removing the admin from the common reset case. The boundary is:

- No `POST /api/auth/register` endpoint, and so no registration policy to decide or enforce.
- No email verification step. The address on an account is admin-supplied and unverified; it is the
  address password-reset links and email one-time codes go to, and access to the mailbox is the
  proof recovery uses.
- A reset link is bound to one password change, expires after 24 hours, and clears every session
  and all 2FA state when used.
- Reset mail is sent in a background task, so a known and an unknown address take comparable time.
  Delivery failures are logged server-side; the caller sees only an accepted request.

This is a deliberate fit for the current stage: DockB is a writing tool with a small, known set of
users, and a CLI is the right weight for creating and administering accounts. Opening DockB to
untrusted users would require a hosted registration and verified-email recovery flow, and this
decision would be revisited then.

### The admin CLI

`dockb users <command>` creates, lists, blocks, unblocks, deletes, undeletes, resets a password,
disables 2FA, and assigns a manuscript to an account. The command table and each command's refusals live in
`src/dockb/cli/README.md`, which is where that contract is maintained; what follows is why the
lifecycle is a CLI at all and what the commands have in common.

`set-password` is also the only way to give an **OAuth-only account** a usable password. The editor's
sign-in gate is password-only (see §7, *First use must change the password*), and a provider account's
`password_hash` is `NULL`, so without this command such an account cannot open the editor at all. That
is the accepted cost of one uniform sign-in screen: the person set is small and known, and the CLI is
the tool that administers it.

None of these reach into a running server. `block`, `delete` and `set-password` end a live session by
stamping `credentials_changed_at`, which the server compares on its next request — the CLI cannot evict
an in-memory session it does not own, and the table does not claim it does. A blocked or deleted
account still refuses a login *after* its password is verified, so the CLI's answer and the login
route's answer cannot be used to learn whether an account exists.

`delete` is a **soft** delete, so the row, its `app_state`, and its OAuth links survive. Nothing is
lost when an account is removed, and manuscripts stay attributable to the account that wrote them —
a deleted account's documents are recovered with `dockb users assign`, not destroyed with it (§10). A
soft-deleted username stays taken, since the row holding it is still
present — which is why `undelete` exists, and why `list` shows deleted rows rather than hiding them:
an account that is deleted and one that never existed are different states, and hiding the first would
make the second look like it.

`--yes` is required on `delete`. It is the one command whose effect an administrator cannot undo by
running its own name again, the username is a bare positional argument, and the cost of a mistyped one
is somebody losing access to their account. Every other command is reversible or self-evidently what it
says.

`undelete` clears `deleted_at` and nothing else. It deliberately does **not** re-arm
`must_change_password` or re-issue a password: the account's credentials survived the delete
untouched, so an undelete restores what was there rather than inventing a new state. It does stamp
`credentials_changed_at`, because a session that predates the delete must not come back to life with
it — otherwise delete followed by undelete would quietly reinstate a session issued while the account
was supposed to be gone.

`AccountStore.from_env()` is removed. It had no callers, and it was wrong twice over: it rooted the
store at `DOCKB_CHAPTERS_DIR` directly rather than through `resolve_document_base_dir`, so it would
have missed the default base directory and the git provisioning the server does, and it raised its own
message for a missing `DOCKB_SECRET_KEY` where the server raises a different one. The CLI resolves the
base directory the same way the server does and reports the same missing-setting errors, so the two
cannot drift.

### Usernames

A username is a name, not an address, and it is the identity key for sessions, cookies and app state
(§3). It is stored lowercased with surrounding whitespace stripped, and is `UNIQUE`.

Normalizing is not cosmetic. SQLite compares `TEXT` case-sensitively, so without it `Brian` and
`brian` would be two accounts — and since documents are owned by an account id resolved from the
username, a case variant would split one person's manuscripts across two owners. The CLI rejects a username that differs
from an existing one only by case or surrounding whitespace.

`email` is a separate, admin-supplied property that is **not verified** and is not an identity. It is
nullable, because a row created by a federated login may lack one, and `UNIQUE`, because
§10 decides accounts are never merged by an address — making the address unique removes the ambiguity
that a merge would have had to resolve. The CLI requires a non-empty address and reports a duplicate
as an error rather than silently refusing it.

Two consequences follow from `UNIQUE`, and both need the other nullable. A row with no password — one
created by a federated login — stores `NULL` rather than `''`, because `NULL`
does not collide under a unique constraint and `''` would. And a person who signs in with a provider
*and* holds a password account cannot have both when the provider reports the same address. §10
already records the cost of not linking accounts; this is a second instance of it.

An existing database may already hold addresses the index refuses, because a local-mode row used to be
written with `''` before local mode was removed, and a provider could report one address twice. The schema migration clears them —
blanks to `NULL`, and among duplicates the earliest row keeps the address — because otherwise the index
cannot be created and the backend will not start. This discards an unverified address, so every affected
account is logged by username for the operator to re-supply through the CLI.

A federated login reporting an address another account already holds is **refused**. The refusal is
raised before anything is written, so a failed attempt leaves neither a `users` row nor a provider
link. An account repeating *its own* address on a later sign-in is not a collision and proceeds.
Locking a person out of DockB over a provider-reported address is the accepted cost of the
constraint; an email the admin supplied can be re-supplied through the CLI, and one a provider
supplied is unverified and therefore not an identity.

### Passwords

- Passwords are stored as **Argon2id** hashes (`argon2-cffi`), not salted SHA-256. The
  parameters come from OWASP's Password Storage Cheat Sheet. One dependency is worth it: the
  endpoint is eventually public, and PBKDF2 is CPU-cost-only, so a GPU cracks it far faster.
  That cheat sheet lists five Argon2id profiles of *equal* defence, differing only in how they
  trade CPU against RAM, so "the OWASP parameters" is not a number and has to be named. DockB
  takes the strongest and the most RAM-hungry of the five, `m=47104` (46 MiB), `t=1`, `p=1`:
  the trade runs the right way for a server, where a login is rare and RAM is not the scarce
  resource. Dropping to `m=19456, t=2, p=1` is an equal-strength change for a small host, and
  is one constant in `passwords.py`.
- The hash is also **peppered** with a key derived from `DOCKB_SECRET_KEY`, keyed in with HMAC
  before Argon2 sees it. Argon2 has no pepper parameter of its own. Without this, a stolen
  `dockb_app.db` is an offline cracking target: the salt is per hash, but it is *stored*, so
  every guess can be tried locally at 46 MiB a time. The pepper is what makes a stolen database
  alone insufficient. It is domain-separated from the Fernet token key, which is
  `sha256(secret)` outright, so the two can be rotated apart.
- The pepper has two costs, both accepted:
  - **`DOCKB_SECRET_KEY` becomes load-bearing.** It cannot be optional, so `wire()`'s current
    habit of substituting an ephemeral secret when it is unset has to stop for password login.
    An ephemeral pepper would differ on every restart and lock every user out.
  - **Rotating it locks everyone out**, because every stored hash was keyed with the old one.
    Email recovery can mint a new hash and clears TOTP state when used, but it needs SMTP
    configured; `dockb users set-password` remains the fallback. Token encryption already has
    this property (`TokenEncryptor.try_decrypt` returns `None` after a rotation), so this is not a
    new class of operational surprise — but it is a new way to lose access to accounts, and the
    two should be rotated separately.
- The verification runs off the event loop. Argon2id is deliberately slow and memory-hard, and
  asyncio is cooperative and single-threaded: a blocking call in an `async def` route stalls
  every concurrent request for its full duration, whether or not it releases the GIL. The login
  route is therefore `async def` and offloads verification with
  `fastapi.concurrency.run_in_threadpool`, leaving the rest of `AuthService` synchronous.
- The offload belongs at that route and nowhere else, because the other caller has no event loop
  to stall: the CLI generates, hashes and resets passwords in a plain synchronous process. So
  `passwords.py` is a synchronous module throughout, and `run_in_threadpool` is applied where the
  asynchronous caller is.
- The not-found path verifies against a precomputed dummy hash, so that a request for a
  non-existent username costs the same as a wrong password. Skipping it is a reliable username
  oracle. The dummy is hashed with **the same Argon2id parameters** as a real one — a cheaper
  dummy reintroduces the timing difference it exists to remove — so the test asserts its
  parameters, not merely that it verifies `False`. It is deliberately *not* peppered: Argon2id
  costs the same whatever it is given, so equalising what a rejection costs does not require
  equalising the secret in front of it, and leaving the dummy a constant means the control does
  not change shape when the pepper does.
- An account with no password at all — a provider-only row, whose `password_hash` is `NULL` — is
  verified against that same dummy rather than rejected early. It has to cost the same too, or
  "this account has no password" becomes a free oracle for anyone who can guess a username.
- For the same reason a **blocked** or **deleted** account is still verified against its own hash
  before the refusal. Turning one away on sight costs nothing, which would make "this account is
  blocked" a free oracle in exactly the way the dummy exists to prevent. The block is checked after
  the password is proved, never instead of it.
- Passwords are compared as submitted, with **no Unicode normalization**, per NIST SP 800-63B:
  normalizing would make a password the person did not choose verify against one they did.
- Login is rate limited per username and per IP, by **exponential backoff** rather than lockout
  (decided). The federated flow never needed this — Google and GitHub did the throttling — and a
  password endpoint has to do it. Backoff, not a lockout, because DockB's user set is small and
  known: a hard lockout is a weapon anyone can point at the one legitimate user, and for a
  single-user install that user is the owner. Backoff slows the same attacker without ever
  closing the door to the person who owns it. Each consecutive failure lengthens the delay, and it
  decays back to zero after a quiet period. Both counters are in-memory and reset on restart,
  matching the existing in-memory `SessionManager`; the limit is therefore per server process,
  not per deployment.
- **A successful login clears both the username and the IP counter.** Someone who fumbles twice
  and then signs in correctly should not be left throttled for the rest of the window.
- The policy is a minimum of 12 characters and a maximum of 128, with no composition rules. NIST
  SP 800-63B prefers length and a blocklist over character classes, and rules about capitals,
  digits and symbols push people toward predictable substitutions. The maximum bounds the Argon2
  cost of an over-long submission, so it is checked *before* hashing rather than after. The
  length is counted in characters, not bytes.
- Refusing to change a password to the one already in force is **not** part of this policy: it
  needs the stored hash and a verification, so it belongs to `AuthService`. The policy itself is
  length only.

### Changing a password

Changing a password requires proving the **current** one (decided), even though the caller already
holds a session. The session is the thing being defended: without the check, anyone who walks up to
an unlocked browser, or who has stolen a session cookie, can change the password and take the account
over permanently — a stolen session that can only read is a much smaller problem than one that can
lock the owner out. It costs one field, and it does not burden the first-use case, because a user
arriving at the change form with `must_change_password` set knows the temporary password they
just signed in with.

Proving the current password means verifying it, not comparing it: a non-empty new password is
rejected when it verifies against the stored hash. That is why the refusal needs the hash and so
belongs to `AuthService` rather than to the policy, which never sees a hash.
- A password that fails the policy raises one error carrying the reason, because the two callers
  render it differently — the CLI to stderr, the route as a client error — and neither should have
  to re-derive which rule was broken.

### Temporary passwords

The CLI generates the temporary password with `secrets`, prints it **once**, and sets
`must_change_password`. It is never logged, and no command takes one as an argument, because an
argument is recorded in the shell history and the process table. There is no way to supply your own:
an administrator who wants to choose a person's first password has them sign in on the generated one
and change it, which is the flow the temporary password exists to start. The generated value is exempt
from the minimum length, since its entropy comes from generation rather than from the person choosing
it.

So the exemption is an argument to the policy check rather than a different policy: a generated
value still has to pass the maximum, and the first thing a user does with a temporary password is
replace it with one that passes the minimum.

An administrator reads it off the console and passes it to the user out of band. The initial
temporary password is not emailed: an unverified address is not a safe destination for a credential
that already grants access. The same address can carry a short-lived reset link after the user has
an account, where mailbox access is the recovery proof.

### First use must change the password

`must_change_password` is enforced, not merely displayed. A login on a temporary password succeeds
and mints a session, but the gate then serves **only** the routes needed to get out of the
situation: `POST /api/auth/change-password`, `POST /api/auth/logout`, and `GET /api/auth/me`. Every
manuscript route, and the app-state routes that carry the editor's record, are refused with 403
`password_change_required` until the password changes. A flag that is shown without being enforced
is not a control, and the user would otherwise keep the temporary password indefinitely.

`GET /api/auth/me` is among the three because the editor needs to know *who* it is talking to and
that a change is pending, in order to render the change-password screen at all. It returns
`password_change_required`, and it reads only the account row. It is not a way to the data: every
route that serves a manuscript is still closed.

The change is enforced by `get_current_user`, which is the dependency the manuscript routers are
registered with, so it covers every gated route in one place rather than needing each router to
remember. The three exceptions are the auth router's own routes, which authenticate through
`get_authenticated_user` instead — the same check without the must-change refusal.

### Changing the password ends the session that asked

Setting a password stamps `credentials_changed_at`, and `resolve_session` refuses any session older
than that stamp. This is the CLI's block-and-reset rule (§ *Blocking, deletion, and invalidating a
live session*) applying to the user's own change, and it is left to apply rather than carved out:
one rule, "a credential change ends every session that predates it", is easier to reason about than
one with an exception.

The cost is that a first-time user signs in twice — once on the temporary password, once on the
password they just chose. The change-password route says so in its response (`signed_out: true`) and
the editor presents the sign-in gate again, rather than leaving the user on a page whose every
request is about to fail with 401. The editor does **not** sign the user straight back in with the
new password: doing so would mean holding it in memory to post a second time, so the user types it.

### What the editor shows (decided)

Three screens, in the order a first-time user meets them. The gate is password-only — no provider
buttons — so the sign-in screen is a username field, a password field, and **Sign in / Cancel**.

- **Sign in** posts `POST /api/auth/login/password`. A 401 renders the server's own generic
  `invalid_username_or_password` message, because the route refuses a wrong password, an unknown
  username and a blocked account identically and the form must not become an account-status oracle
  by re-deriving which one it was. A 429 renders a "wait before trying again" message instead. A
  response with `two_factor_required: true` opens the code dialog instead of a session.
- **Forgot password?** opens a request dialog that posts the account address to
  `POST /api/auth/password-reset/request`. It always acknowledges with the same message when email
  is configured; the reset link carries a 24-hour token back to `/editor/?reset-password=<token>`.
- **Two-factor challenge** explains whether the account uses TOTP or email, posts the code and the
  challenge to `POST /api/auth/2fa/verify`, and only then accepts the session. A wrong or expired
  code is shown inline and leaves the dialog open.
- **Set up two-factor authentication** is offered after every interactive login on an account with
  no second factor. It is informational and skippable with **Not now**: dismissing it does not gate
  the manuscript. Enrollment offers TOTP (secret, provisioning URI, QR code) or an email one-time
  code, and enables the chosen method only after a code checks out.
- **Change your password** appears when `/api/auth/me` or the login response reports
  `password_change_required`, and is shown *before* any manuscript state is loaded, so the editor
  never issues a request that is about to be refused. It asks for the current password and the
  replacement, and carries a **Sign out** button: logout is one of the three reachable routes
  precisely so somebody who signed in on another person's temporary password can get back to the
  gate, and a dialog with no way out of it is a trap.
- **Sign in again** follows a successful change, with a message saying the password changed.
- **Reset password** opens from `/editor/?reset-password=<token>`, takes the new password and its
  confirmation, and posts the token to `POST /api/auth/password-reset/confirm`. On success it says
  the password changed and asks the writer to sign in; the spent token and every session and 2FA
  row for the account are gone.

**Ending a session** has two entrances, both posting `POST /api/auth/logout`: **File → Sign out** in
the editor's menu, for a writer simply finished for the day, and the change-password dialog's
**Sign out** button above, which exists for a narrower reason — somebody who signed in on another
person's temporary password must have a way out of a screen that will not let them past it. What the
menu does once the session ends is step 6 below.

Both password fields are `type="password"`. The autocomplete hints are what matter rather than the
masking: `autocomplete="username"`, `"current-password"`, and `"new-password"`. Paste is allowed,
because refusing it is hostile and buys nothing. A submitted password is never logged and never
echoed back in an error message — the field is cleared on a refusal instead, so a wrong guess does
not leave the value sitting in the DOM.

A 403 `password_change_required` arriving later, on a manuscript request, needs no editor handling:
every server path that sets `must_change_password` also stamps `credentials_changed_at`, which
refuses the session outright, so that request would be a 401 rather than a 403. The flag can only be
true when the editor is booting.

### Blocking, deletion, and invalidating a live session

`blocked_at` and `deleted_at` both refuse a login, and both are re-checked on every gated request
by re-reading the account row. Login reports the same generic failure for a wrong password, an
unknown username, and a blocked account, so the form is not an account-status oracle.

Blocking does **not** work by evicting the session at the moment of the block, because there is no
in-process block to evict from: the only thing that blocks is `dockb users block`, and the CLI is a
separate process from the server that cannot reach the server's in-memory `SessionManager`.

`users.credentials_changed_at` is what actually enforces it, and it covers blocking, deletion and
password resets with a single comparison. The column is stamped whenever a credential is set, reset,
blocked or deleted, and the server compares it against the session's creation time on every request,
refusing an older session. The value lives in the database, so the check works across processes, and
it costs nothing extra because the request already reads the account row to learn whether the
account is blocked.

A refused session is also **dropped**, not just left not resolving. Refusal here is permanent rather
than temporary — a stamp only moves forward, and a block or delete is not undone — so a
`SessionContext` kept in that state could never serve a request again while holding its job queue
and doc cache. The block, delete and reset paths depend on this too, since the CLI that causes them
cannot reach the server's sessions to evict them.

Recording a session's creation time is therefore part of the design rather than an implementation
detail: `SessionManager.create()` has to keep it, or the comparison has nothing to make.

### The session cookie

The session cookie is tightened to `SameSite=Strict` for the password path, where a form post has no
`state` or PKCE to protect it. It is scoped to `/api` (§4) and the editor is served same-origin from
`/editor/` (§6), so a cross-site form post to a gated route carries no cookie.

The cookie signs the username and a random **session id**. Each sign-in adds an id to the user's one
`SessionContext`, and a request is accepted only when its cookie's id is still held there. Signing
out removes that device's id, and the context goes once no id is left; a context the credentials
changed after is replaced on the next sign-in rather than reused. So a cookie copied before a
sign-out or a password change stays dead even after the owner signs in again, while signing in or
out on one device leaves the user's other devices signed in.

### Password recovery and two-factor authentication (decided)

A reset request takes an address and returns `202` without revealing whether an account holds it
(or `429` when the address, or the caller, has asked too often — see the email limits in
`src/dockb/controllers/README_API.md`);
the mail goes out after the response, and a delivery failure is logged rather than echoed back. A
valid token permits one password change within 24 hours. Using it stamps `credentials_changed_at`,
which ends all sessions, and clears pending enrollments, email OTPs, reset tokens, and login
challenges. It **keeps** the configured 2FA method and secret: the token proves only that the caller
can read the account's email, so a reset must not get round an authenticator app, and the next
sign-in with the new password still asks for the second factor. A writer who has lost their second
factor asks an administrator to run `dockb users disable-2fa`. An administrator can still use
`dockb users set-password`; the HTTP flow does not replace that command.

An account has **one** second factor: `totp` or `email`. Enrolling is refused while one is set, so a
session alone can never replace it; removing it needs a current code. TOTP enrollment creates a random secret and
an `otpauth://` URI compatible with common authenticator apps; codes allow one step of clock skew.
A code is accepted once: each account remembers the newest time step it signed in or removed 2FA
with and refuses that step and older ones. The enrollment code is not spent, so the first sign-in
may reuse it.
Email enrollment sends a six-digit code that expires after five minutes and can be resent. A
password sign-in on a 2FA account returns a five-minute challenge instead of a session; only
`POST /api/auth/2fa/verify` turns that challenge into the normal session response. Wrong, expired,
and already-used challenges and codes all fail the same way. A challenge stops working after five
wrong codes, wrong codes against the remove-2FA route back off as failed passwords do, and one
address may check at most 60 codes a minute, because a six-digit code is otherwise guessable.

The no-2FA warning is informational and skippable, so it cannot lock a writer out of manuscripts.
There is no SMS factor and no email verification: the address is an admin-supplied recovery
destination, not an identity.

The column-by-column schema and the store's accessors are in
`src/dockb/infrastructure/accounts/README.md`.

## 8. Flow in full (reference)

1. The editor asks `GET /api/auth/config`, which always reports `login_required: true`, and shows
   the password-only sign-in gate. The backend's OAuth routes remain available by URL, but the
   editor offers no provider buttons; an OAuth-only account needs `dockb users set-password` before
   it can use the editor.
    - **Password:** the editor posts the username and password to `POST /api/auth/login/password`,
      which verifies the Argon2id hash. An account with 2FA gets a short-lived challenge instead of
      a cookie; `POST /api/auth/2fa/verify` exchanges the challenge and code for the server-side
      session and its HttpOnly cookie. Otherwise the login response starts the session directly and
      carries the profile, `password_change_required`, `two_factor_enabled`, and
      `two_factor_method`. A first-time user whose `must_change_password` is set is then served only
      `/api/auth/me`, `/api/auth/change-password` and `/api/auth/logout`, and is shown the
      change-password screen until the password changes. On an interactive login without 2FA, the
      editor also offers enrollment, which the writer may skip.
    - **Forgotten password:** the editor posts the account address to
      `POST /api/auth/password-reset/request`. The mail carries a 24-hour link to
      `/editor/?reset-password=<token>`; the editor posts the token and new password to
      `POST /api/auth/password-reset/confirm`, which ends sessions and keeps 2FA.
2. A successful password and second-factor exchange gives the editor a session. Every API call
   after carries its cookie. `GET /api/app/state` and `PUT /api/app/state` are then per-user as the
   UI record requires; `GET /api/auth/me` returns the signed-in user's profile, whether a password
   change is owed, and the configured 2FA method, and doubles as a session check from the editor.
3. The editor ends the session with `POST /api/auth/logout`, which drops the server-side context and
   deletes the cookie, then clears the manuscript state it was holding and returns to step 1. This is
   `File → Sign out`; a logout that fails leaves the session in place, because the server still has it
   and the editor would otherwise show a gate that the very next request walks back through.

## 9. Open questions

None. The two this document held — the store layout for per-user ownership, and what a
document belonging to a soft-deleted account should mean — were settled by the ownership work and
are recorded in §10.

Proposed changes for hundreds of users, self-registration, and sessions that survive a restart are in
`README_auth_scaling.md`.

## 10. Resolved questions

Settled while the design was implemented, or decided since:

- **First-run UX** — no session opens the Sign-in gate; after a live session the editor restores
  the last document or shows the select-document modal (`README_markdown_editor_ui.md` §9).
- **Session lifetime** — the session cookie lives for `DOCKB_SESSION_TTL_MINUTES` (default 60)
  minutes. In its last five minutes, the writer's first key press, click or scroll makes the editor
  call `POST /api/auth/refresh`, which issues a fresh cookie for the same sign-in, so a session
  stays open while it is used and ends an hour after it stops being used. A request refused with a
  401 brings the sign-in gate back over the open editor, so unsaved work survives. Sessions do not
  survive a backend restart (the in-memory `SessionManager` does not), and
  a re-login on restart is accepted for the desktop app.
- **SQL storage** — the SQLite store uses the stdlib `sqlite3` module with sync handlers, not
  SQLAlchemy; the store is small, local, and single-process, and an ORM adds nothing there. A
  future Postgres migration re-implements `AccountStore` behind the same interface.
- **State/PKCE memory** — pending login states (with their PKCE verifiers) are valid for 10
  minutes and single-use; storing them alongside the code-swap protects logins against CSRF and
  code-swapping, matching the security goals in §4.
- **Every user signs in** — there is no local mode; `requires_login` is unconditionally true and no
  environment variable can make a gated route serve an unauthenticated caller (§6).
- **Account linking** — not supported. Every provider account, and every password account, is its
  own `users` row, and accounts are never merged by email. Linking on a verified email is an
  account-takeover vector: an attacker registers the victim's address first, and when the victim
  later signs in with a federated provider under that same address, a naive merge hands them the
  attacker's account. Doing no linking means the vector does not exist; the cost is that one person
  using two providers has two accounts.
- **The store layout for per-user document ownership** — one directory *and* one git repository
  per account, below one shared base directory, so a document's markdown lives under the account
  that owns it and no commit can ever span two accounts. The alternative — one repository with
  per-user subdirectories — would put every account's files in one history, and a commit there
  could stage another account's work. Each account therefore has its own repository, and history
  does not travel between them: a document adopted by `dockb users assign` enters its new
  account's history as its first commit rather than by stitching commits across.
- **Documents belonging to a soft-deleted account** — reassigned, by an administrator, with
  `dockb users assign`. They are not shown to an administrator-only view and not hidden from
  everyone: a soft delete keeps the row and the manuscripts stay attributable to the account that
  wrote them, but a deleted account cannot sign in, so its documents are in nobody's library and
  no HTTP route can reach them. Assignment *from* a deleted account is therefore allowed, and it
  is the recovery path; assignment *to* one is refused, because a manuscript handed to an account
  that cannot authenticate would be hidden again. The command is command-line only and has no
  counterpart in the editor, so there is no question of which signed-in account may take a
  manuscript from another.
- **Machine-to-machine credentials are separate from user accounts** — the MCP server's service
  credential is not a user account and never appears in `users`. It is a per-prompt bearer token
  held in memory, and is documented in `README_mcp_auth.md`.
- **Password recovery uses the stored address** — reset links and email codes go to the
  admin-supplied address on the account, even though it is unverified and is not an identity. A
  reset proves control of the mailbox for one password change; successful use clears sessions and all
  2FA state.
- **One second factor per account** — TOTP or email OTP, never SMS. TOTP uses PyOTP-compatible
  secrets, and the no-2FA prompt is skippable so a missing second factor never gates manuscripts.
