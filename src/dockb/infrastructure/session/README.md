# Session Infrastructure

## Executive Summary

This package signs the cookie that carries a login session, and limits how often sign-ins and codes can be
tried. The sessions themselves are rows in the account store. For the decisions behind them, see
`README_auth.md` at the repository root.

## Package Structure

```
infrastructure/session/
├── README.md               # This file
├── __init__.py
├── login_throttle.py       # LoginThrottle — backoff after failed sign-ins
├── request_limit.py        # RequestLimit — sliding-window counts per key
└── session_cookie.py       # SessionSigner — signs and verifies the cookie value
```

## Components

### `SessionSigner`

Issues and verifies the backend's own `dockb_session` cookie, a Fernet token over the
session id (`src/dockb/infrastructure/session/session_cookie.py`).

- `sign(session_id: str) -> str` — returns a token carrying the session id.
- `verify(token: str) -> str | None` — returns the session id if the token is ours and
  unexpired, else `None`.
- `ttl_seconds` — the cookie's `max-age`, from `DOCKB_SESSION_TTL_MINUTES` (default 60).
- `expires_in(token: str) -> int` — the whole seconds a token has left, 0 when it is not ours.
- `RequestLimit` (`request_limit.py`) — sliding-window counts per key, used to limit code checks
  and the requests that send email.

The token embeds its own timestamp and an HMAC, so a forged or expired cookie is refused
before the account store is read. The signing
key is derived from `DOCKB_SECRET_KEY` via SHA-256, which is **required**: there is no
ephemeral fallback, because the same secret also encrypts OAuth refresh tokens and peppers
password hashes, so a per-process key would invalidate all three on every restart.

The cookie is set `HttpOnly` and `samesite="strict"`, with `path="/api"`. The whole
manuscript API lives under `/api`, so the cookie reaches everything that
authenticates it while being withheld from the rest of the host — the `/callback`
page that sets it, the editor shell at `/editor/`, and the interactive docs at
`/docs` and `/openapi.json`.

`strict` withholds a cookie from *cross-site* requests, which is what a `file://` renderer
loading the app from disk produced — the reason OAuth mode was unreachable from the editor. The
fix was to remove the cross-site request, not to weaken this attribute to `none`:
`SameSite=None` would have required `Secure`, an https origin, and would have let the cookie
ride along on requests from any site. The editor is same-origin with the API because the backend
serves the renderer itself (`dockb/editor_shell.py`), and the OAuth callback is a top-level
navigation to a loopback URL on this same origin, so both still carry the cookie. `strict` is
strictly stronger than the `lax` this replaces, and password sign-in needs it: a cross-site form
post carries no `state` or PKCE to protect it. Nothing in the renderer sets
`credentials: "include"`, because a same-origin request carries the cookie by default. See
`README_auth.md` §4.
