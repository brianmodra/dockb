"""Sign-in for the backend: password login, the OAuth loopback flow, and session cookies.

``AuthService`` is the thin orchestration behind the auth routes. For a password it
verifies the Argon2id hash and starts the server-side session. For a provider it issues a
consent URL (remembering state + PKCE verifier), completes the loopback callback (validate
state, exchange the code, upsert the account, encrypt the refresh token, start the
server-side session), and hands out the signed session cookie.

**Every request requires a sign-in.** There is no mode in which an identity is served
without one — see ``README_auth.md`` §6. The single signing-in identity is a username and
password; OAuth providers are an alternative way to reach an account, not an alternative to
the gate.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pyotp

from dockb.infrastructure.accounts.store import AccountStore, normalize_username
from dockb.infrastructure.email.service import EmailService, EmailUnavailableError
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.oauth.provider import OAuthProvider, OAuthProviderError
from dockb.infrastructure.session.login_throttle import LoginThrottle
from dockb.infrastructure.session.request_limit import RequestLimit
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.infrastructure.session.session_manager import SessionManager
from dockb.passwords import DUMMY_HASH, hash_password, verify_password

# One message for every refusal. What actually went wrong stays in the server's log; the
# caller is told the same thing whether the username is unknown, the password is wrong,
# or the account is blocked or deleted.
_LOGIN_REFUSED = "invalid username or password"
_CHALLENGE_TTL_SECONDS = 300
_EMAIL_OTP_TTL_SECONDS = 300
_RESET_TTL_SECONDS = 86400
_ENROLLMENT_TTL_SECONDS = 300
# A username never contains a newline, so it separates the two fields a cookie signs.
_COOKIE_SEPARATOR = "\n"
# A six-digit code has only a million values, so each challenge allows this many wrong
# codes before it stops working and the caller must sign in with the password again.
MAX_WRONG_CHALLENGE_CODES = 5
# Code checks from one address, across every account, so many accounts cannot be guessed
# at once from one place.
_CODE_CHECKS_PER_ADDRESS = ((60, 60.0),)
# Emails to one address, so the server cannot be used to flood someone's inbox.
_EMAILS_PER_RECIPIENT = ((1, 60.0), (5, 3600.0))
# Email-sending requests from one address, across every recipient.
_EMAIL_REQUESTS_PER_CALLER = ((20, 3600.0),)


class InvalidTwoFactorError(Exception):
    """The supplied 2FA challenge or code was wrong, stale, or already used."""


class TooManyWrongCodesError(InvalidTwoFactorError):
    """The challenge took too many wrong codes and no longer works."""


class TwoFactorAlreadyEnabledError(Exception):
    """The account already has a second factor, which only a current code can remove."""


class InvalidResetTokenError(Exception):
    """The supplied password-reset token was wrong, stale, or already used."""


@dataclass(frozen=True)
class PasswordLoginResult:
    """The immediate result of a password check, before any required second factor."""

    username: str
    challenge: str | None = None
    method: str | None = None

    @property
    def requires_two_factor(self) -> bool:
        """Whether a second factor must be completed before a session exists."""
        return self.challenge is not None


@dataclass(frozen=True)
class TwoFactorEnrollment:
    """What the editor needs in order to display an enrollment choice."""

    method: str
    secret: str | None = None
    provisioning_uri: str | None = None


class UnknownProviderError(ValueError):
    """Raised when a login is requested for a provider that is not configured."""


class InvalidLoginStateError(ValueError):
    """Raised when the callback presents an unknown, stale, or forged state."""


class LoginFailedError(Exception):
    """Raised when a sign-in is refused, for any reason the caller must not be told.

    One exception for a wrong password, an unknown username, a blocked or deleted
    account, and an account with no password at all. The reason changes what the caller
    does next, but it is not something the form is allowed to reveal, so it lives in the
    message for the log and never in the response.
    """


class PasswordUnchangedError(Exception):
    """Raised when a password change asks for the password already in force.

    Separate from LoginFailedError because it is not a failed authentication: the caller
    proved who they are and then asked for something pointless, so the route answers
    differently and says why.
    """


class RateLimitedError(Exception):
    """Raised when a sign-in arrives while a backoff is still in force.

    Distinct from LoginFailedError so the caller learns whether to slow down or to
    re-prompt, and carries the remaining seconds so the route can say how long.
    """

    def __init__(self, retry_after: float) -> None:
        super().__init__(f"too many failed attempts; retry in {retry_after:.0f}s")
        self.retry_after = retry_after


def _stored_hash(credentials: dict[str, Any] | None) -> str:
    """Return the hash to verify against, or the dummy when there is no account.

    An unknown username and an account with no password both verify against the dummy, so
    every refusal costs one Argon2 evaluation and none of them is distinguishable by how
    long it took.
    """
    if credentials is None:
        return DUMMY_HASH
    return credentials["password_hash"] or DUMMY_HASH


def _may_sign_in(credentials: dict[str, Any]) -> bool:
    """Whether the account's lifecycle state allows a sign-in."""
    return not credentials["blocked_at"] and not credentials["deleted_at"]


def _credentials_changed_since(stamp: str | None, session_started: datetime) -> bool:
    """Whether the credentials were stamped at or after *session_started*.

    Read as instants rather than compared as strings, because one comes from SQLite and
    the other from the session clock. Equal counts as changed: at second resolution the
    two cannot be told apart, and a session created in the same instant as a reset must
    not survive it. A NULL stamp means no credential has ever been recorded, which is
    every federated account, and there is nothing to have invalidated.
    """
    if not stamp:
        return False
    return datetime.fromisoformat(stamp) >= session_started


class AuthService:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """Orchestrates sign-in and hands out backend session cookies."""

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        # five collaborating singletons, injected explicitly for composition
        self,
        providers: dict[str, OAuthProvider],
        pending_store: PendingLoginStore,
        account_store: AccountStore,
        session_manager: SessionManager,
        signer: SessionSigner,
        *,
        pepper: bytes,
        email_service: EmailService | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._providers = providers
        self._pending = pending_store
        self._accounts = account_store
        self._sessions = session_manager
        self._signer = signer
        self._email = email_service
        self._pepper = pepper
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._throttle = LoginThrottle(self._clock)
        self._code_throttle = LoginThrottle(self._clock)
        self._code_checks = RequestLimit(self._clock, _CODE_CHECKS_PER_ADDRESS)
        self._challenge_failures: dict[str, int] = {}
        self._challenge_lock = threading.Lock()
        self._last_totp_step: dict[str, int] = {}
        self._emails_per_recipient = RequestLimit(self._clock, _EMAILS_PER_RECIPIENT)
        self._email_requests_per_caller = RequestLimit(self._clock, _EMAIL_REQUESTS_PER_CALLER)
        self._totp_lock = threading.Lock()
        self._pending_enrollments: dict[str, tuple[str, str | None, datetime]] = {}
        self._enrollment_lock = threading.Lock()

    @property
    def requires_login(self) -> bool:
        """Always true. No configuration makes a gated route serve an anonymous caller."""
        return True

    @property
    def providers(self) -> list[str]:
        """The names of the configured OAuth providers, empty when there are none."""
        return list(self._providers)

    @property
    def email_available(self) -> bool:
        """Whether outbound email is configured for recovery and 2FA."""
        return self._email is not None and self._email.configured

    def login_with_password(self, username: str, password: str, *, client_ip: str) -> PasswordLoginResult:
        """Check *password* and either sign in or return a required second factor.

        Raises LoginFailedError for every refusal and RateLimitedError when the backoff
        is still in force. *client_ip* is the caller's address, used only to throttle.
        """
        key = normalize_username(username)
        remaining = self._throttle.delay_for(key, client_ip)
        if remaining > 0:
            raise RateLimitedError(remaining)

        credentials = self._accounts.get_credentials(key)
        verified = verify_password(self._pepper, password, _stored_hash(credentials))
        if not verified or credentials is None or not _may_sign_in(credentials):
            self._throttle.record_failure(key, client_ip)
            raise LoginFailedError(_LOGIN_REFUSED)

        self._throttle.record_success(key, client_ip)
        state = self._accounts.get_two_factor_state(key)
        method = state["method"] if state else None
        if method is None:
            self._accounts.record_login(key)
            self._start_session(key)
            return PasswordLoginResult(key)
        if method == "totp":
            return PasswordLoginResult(key, challenge=self._issue_login_challenge(key, method), method=method)
        if method == "email":
            self._send_email_code(key, client_ip=client_ip)
            return PasswordLoginResult(key, challenge=self._issue_login_challenge(key, method), method=method)
        raise InvalidTwoFactorError("unsupported two-factor method")

    def complete_two_factor_login(self, challenge: str, code: str, *, client_ip: str = "") -> str:
        """Verify *code* for *challenge*, then start the pending session.

        The challenge stops working after ``MAX_WRONG_CHALLENGE_CODES`` wrong codes, and
        one address may check only so many codes a minute; RateLimitedError says how long
        to wait.
        """
        self._limit_code_checks(client_ip)
        if not challenge or not code:
            raise InvalidTwoFactorError("invalid two-factor code")
        now = self._now()
        token_hash = self._hash("login-challenge", challenge)
        username = self._accounts.get_login_challenge(token_hash, now=now)
        if username is None:
            raise InvalidTwoFactorError("invalid two-factor challenge")
        credentials = self._accounts.get_credentials(username)
        if credentials is None or not _may_sign_in(credentials):
            raise InvalidTwoFactorError("account can no longer sign in")

        try:
            self._require_second_factor(username, code, now=now)
        except InvalidTwoFactorError:
            self._count_wrong_challenge_code(token_hash, now=now)
            raise

        with self._challenge_lock:
            self._challenge_failures.pop(token_hash, None)
        if self._accounts.consume_login_challenge(token_hash, now=now) != username:
            raise InvalidTwoFactorError("invalid two-factor challenge")
        self._accounts.record_login(username)
        self._start_session(username)
        return username

    def limit_email_request(self, address: str, *, client_ip: str = "") -> None:
        """Count a request to email *address*, raising RateLimitedError over the limit.

        The count is by the address asked for, whether or not an account holds it, so
        the limit says nothing about which addresses are registered.
        """
        for limit, key in (
            (self._email_requests_per_caller, f"ip:{client_ip}"),
            (self._emails_per_recipient, f"email:{address.strip().lower()}"),
        ):
            wait = limit.take(key)
            if wait > 0:
                raise RateLimitedError(wait)

    def request_password_reset(self, email: str) -> None:
        """Mail a single-use reset link to the account owning *email*, if any."""
        user = self._accounts.get_user_by_email(email.strip().lower())
        if user is None:
            return
        token = secrets.token_urlsafe(32)
        self._require_email_service().send_password_reset(user["email"], token)
        self._accounts.issue_password_reset(
            user["username"],
            token_hash=self._hash("password-reset", token),
            expires_at=self._expiry(_RESET_TTL_SECONDS),
        )

    def reset_password(self, token: str, new_password: str) -> None:
        """Replace the password named by a valid reset *token*, keeping the second factor.

        The token proves only that the caller can read the account's email, so it must not
        get round an authenticator app: 2FA stays, and the next sign-in still asks for it.
        Live sessions end, and any sign-in challenge or code issued before the reset stops
        working. A writer who has lost their second factor asks an admin to run
        ``dockb users disable-2fa``.
        """
        new_hash = hash_password(self._pepper, new_password)
        username = self._accounts.consume_password_reset(self._hash("password-reset", token), now=self._now())
        if username is None:
            raise InvalidResetTokenError("invalid password-reset token")
        self._accounts.set_password_hash(username, new_hash, must_change_password=False)
        with self._enrollment_lock:
            self._pending_enrollments.pop(normalize_username(username), None)
        self._accounts.clear_pending_sign_ins(username)

    def begin_two_factor_enrollment(self, username: str, method: str, *, client_ip: str = "") -> TwoFactorEnrollment:
        """Start enrollment in TOTP or email OTP for the signed-in *username*."""
        if method not in {"totp", "email"}:
            raise ValueError(f"unsupported two-factor method: {method}")
        key = normalize_username(username)
        self._refuse_when_enrolled(key)
        deadline = self._deadline(_ENROLLMENT_TTL_SECONDS)
        with self._enrollment_lock:
            self._discard_stale_enrollment(key)
            if method == "totp":
                secret = pyotp.random_base32()
                uri = pyotp.TOTP(secret).provisioning_uri(name=key, issuer_name="DockB")
                self._pending_enrollments[key] = (method, secret, deadline)
                return TwoFactorEnrollment(method=method, secret=secret, provisioning_uri=uri)
            self._send_email_code(key, client_ip=client_ip)
            self._pending_enrollments[key] = (method, None, deadline)
            return TwoFactorEnrollment(method=method)

    def confirm_two_factor_enrollment(self, username: str, method: str, code: str) -> None:
        """Enable a pending enrollment once its verification code checks out."""
        key = normalize_username(username)
        self._refuse_when_enrolled(key)
        with self._enrollment_lock:
            pending = self._pending_enrollments.get(key)
            if pending is None or pending[0] != method or self._clock() >= pending[2]:
                raise InvalidTwoFactorError("no pending two-factor enrollment")
            secret = pending[1]
            if method == "totp":
                if not secret or not self._totp_matches(key, secret, code, claim=False):
                    raise InvalidTwoFactorError("invalid two-factor code")
                self._accounts.set_two_factor(key, method="totp", totp_secret=secret)
            else:
                if not self._accounts.verify_email_otp(key, code_hash=self._hash("email-otp", code.strip()), now=self._now()):
                    raise InvalidTwoFactorError("invalid two-factor code")
                self._accounts.set_two_factor(key, method="email")
            self._pending_enrollments.pop(key, None)

    def _refuse_when_enrolled(self, username: str) -> None:
        """Raise TwoFactorAlreadyEnabledError when *username* already has a second factor.

        Enrolling would overwrite the method in force, so a stolen session could swap in
        an authenticator of its own; removing the old one needs a current code instead.
        """
        if self.two_factor_method(username) is not None:
            raise TwoFactorAlreadyEnabledError("two-factor authentication is already enabled")

    def two_factor_method(self, username: str) -> str | None:
        """Return the account's configured 2FA method, if it has one."""
        state = self._accounts.get_two_factor_state(normalize_username(username))
        return state["method"] if state else None

    def disable_two_factor(self, username: str, code: str, *, client_ip: str = "") -> None:
        """Remove the account's 2FA method once *code* proves the second factor.

        The session stays signed in: the code proves the account holder is the one
        asking, so there is no credential change that should end it. Wrong codes back
        off as failed passwords do, so a stolen session cannot guess its way through
        the million values a code can take; RateLimitedError says how long to wait.
        """
        key = normalize_username(username)
        self._limit_code_checks(client_ip)
        remaining = self._code_throttle.delay_for(key, client_ip)
        if remaining > 0:
            raise RateLimitedError(remaining)
        try:
            self._require_second_factor(key, code, now=self._now())
        except InvalidTwoFactorError:
            self._code_throttle.record_failure(key, client_ip)
            raise
        self._code_throttle.record_success(key, client_ip)
        with self._enrollment_lock:
            self._pending_enrollments.pop(key, None)
        self._accounts.clear_two_factor(key, end_sessions=False)

    def _limit_code_checks(self, client_ip: str) -> None:
        """Raise RateLimitedError when *client_ip* has checked too many codes lately."""
        wait = self._code_checks.take(f"ip:{client_ip}")
        if wait > 0:
            raise RateLimitedError(wait)

    def _count_wrong_challenge_code(self, token_hash: str, *, now: str) -> None:
        """Count a wrong code against a challenge, ending it at the limit."""
        with self._challenge_lock:
            failures = self._challenge_failures.get(token_hash, 0) + 1
            if failures < MAX_WRONG_CHALLENGE_CODES:
                self._challenge_failures[token_hash] = failures
                return
            self._challenge_failures.pop(token_hash, None)
        self._accounts.consume_login_challenge(token_hash, now=now)
        raise TooManyWrongCodesError("too many wrong codes")

    def _require_second_factor(self, username: str, code: str, *, now: str) -> None:
        """Raise InvalidTwoFactorError unless *code* is valid for the account's 2FA method."""
        state = self._accounts.get_two_factor_state(username)
        method = state["method"] if state else None
        if method == "totp":
            secret = state["totp_secret"] if state else None
            if not secret or not self._totp_matches(username, secret, code):
                raise InvalidTwoFactorError("invalid two-factor code")
        elif method == "email":
            if not self._accounts.verify_email_otp(username, code_hash=self._hash("email-otp", code.strip()), now=now):
                raise InvalidTwoFactorError("invalid two-factor code")
        else:
            raise InvalidTwoFactorError("no two-factor method configured")

    def resend_email_otp(self, username: str, *, client_ip: str = "") -> None:
        """Send a fresh email OTP to *username*, replacing any earlier one."""
        self._send_email_code(normalize_username(username), client_ip=client_ip)

    def _issue_login_challenge(self, username: str, method: str) -> str:
        token = secrets.token_urlsafe(32)
        self._accounts.issue_login_challenge(
            username,
            token_hash=self._hash("login-challenge", token),
            method=method,
            expires_at=self._expiry(_CHALLENGE_TTL_SECONDS),
        )
        return token

    def _send_email_code(self, username: str, *, client_ip: str = "") -> None:
        address = self._account_email(username)
        self.limit_email_request(address, client_ip=client_ip)
        code = f"{secrets.randbelow(1_000_000):06d}"
        self._require_email_service().send_email_otp(address, code)
        self._accounts.issue_email_otp(
            username,
            code_hash=self._hash("email-otp", code),
            expires_at=self._expiry(_EMAIL_OTP_TTL_SECONDS),
        )

    def _require_email_service(self) -> EmailService:
        if self._email is None:
            raise EmailUnavailableError("email is not configured")
        return self._email

    def _account_email(self, username: str) -> str:
        user = self._accounts.get_user(username)
        email = user["email"] if user else None
        if not email or not email.strip():
            raise EmailUnavailableError("the account has no email address")
        return str(email).strip()

    def _totp_matches(self, username: str, secret: str, code: str, *, claim: bool = True) -> bool:
        """Whether *code* is a TOTP code for *secret* that *username* has not used yet.

        One step of clock skew either way is allowed. Each account remembers the newest
        time step it accepted and refuses that step and every older one, so a code seen
        over a shoulder or in a log cannot be used a second time within its window.
        Enrollment passes *claim* False: its code only proves the authenticator works,
        so it is not spent, and the first sign-in may use the same code.
        """
        totp = pyotp.TOTP(secret)
        now = self._clock()
        typed = code.strip()
        try:
            for offset in (0, -1, 1):
                moment = now + timedelta(seconds=offset * totp.interval)
                if hmac.compare_digest(totp.at(moment), typed):
                    return not claim or self._claim_totp_step(username, totp.timecode(moment))
        except (TypeError, ValueError):
            return False
        return False

    def _claim_totp_step(self, username: str, step: int) -> bool:
        """Record *step* as *username*'s newest accepted step, refusing a step already passed."""
        with self._totp_lock:
            if step <= self._last_totp_step.get(username, -1):
                return False
            self._last_totp_step[username] = step
            return True

    @staticmethod
    def _hash(domain: str, value: str) -> str:
        return hashlib.sha256(f"dockb-{domain}:{value}".encode()).hexdigest()

    def _now(self) -> str:
        return self._clock().isoformat()

    def _deadline(self, seconds: int) -> datetime:
        return self._clock() + timedelta(seconds=seconds)

    def _expiry(self, seconds: int) -> str:
        return self._deadline(seconds).isoformat()

    def _discard_stale_enrollment(self, username: str) -> None:
        pending = self._pending_enrollments.get(username)
        if pending is not None and self._clock() >= pending[2]:
            self._pending_enrollments.pop(username, None)

    def change_password(self, username: str, current_password: str, new_password: str) -> None:
        """Replace *username*'s password, having first proved *current_password*.

        Clears ``must_change_password``, since changing the password is what it asks for.
        Raises LoginFailedError, PasswordPolicyError or PasswordUnchangedError.
        """
        key = normalize_username(username)
        credentials = self._accounts.get_credentials(key)
        verified = verify_password(self._pepper, current_password, _stored_hash(credentials))
        if not verified or credentials is None or not _may_sign_in(credentials):
            raise LoginFailedError(_LOGIN_REFUSED)
        if new_password and verify_password(self._pepper, new_password, credentials["password_hash"]):
            raise PasswordUnchangedError("that is already your password")
        # The policy runs before the store is touched, so a rejected password leaves the
        # stored one in force and no stamp is written.
        new_hash = hash_password(self._pepper, new_password)
        self._accounts.set_password_hash(key, new_hash, must_change_password=False)

    def resolve_session(self, user_id: str) -> str | None:
        """Return *user_id* when its live session and stored credentials still agree.

        None when the session is gone, the account is blocked or deleted, or the
        credentials were changed after the session began. The last of those is what makes
        an admin CLI's block or reset take effect on a session it cannot reach.

        A session refused here is also dropped, rather than merely not resolving. Refusing
        is a permanent state, not a temporary one — a stamp only moves forward, and a block
        or delete is not undone — so a context left behind could never serve a request
        again and would sit holding its job queue and doc cache for the life of the process.
        The block, delete and reset paths all depend on this, since the CLI cannot reach
        the server's sessions to evict them itself.
        """
        session = self._sessions.get(user_id)
        if session is None:
            return None
        credentials = self._accounts.get_credentials(user_id)
        if credentials is None or not _may_sign_in(credentials):
            self._sessions.remove(user_id)
            return None
        if _credentials_changed_since(credentials["credentials_changed_at"], session.created_at):
            self._sessions.remove(user_id)
            return None
        return user_id

    def requires_password_change(self, user_id: str) -> bool:
        """Whether *user_id* signed in on a temporary password and must replace it."""
        credentials = self._accounts.get_credentials(user_id)
        return bool(credentials and credentials["must_change_password"])

    def is_admin(self, user_id: str) -> bool:
        """Whether *user_id* holds the admin role now."""
        account = self._accounts.get_user(user_id)
        return bool(account and account["is_admin"])

    def begin_login(self, provider: str) -> str:
        """Return the *provider*'s consent URL, remembering state + verifier."""
        oauth_provider = self._providers.get(provider)
        if oauth_provider is None:
            raise UnknownProviderError(f"provider not configured: {provider}")
        state, verifier = self._pending.issue(provider)
        return oauth_provider.authorization_url(state, verifier)

    def complete_login(self, state: str, code: str) -> str:
        """Complete the callback: verify state, exchange, upsert, start session. Returns the username."""
        pending = self._pending.consume(state)
        if pending is None:
            raise InvalidLoginStateError("unknown or expired login state")
        oauth_provider = self._providers.get(pending.provider)
        if oauth_provider is None:
            raise InvalidLoginStateError(f"provider not configured: {pending.provider}")
        try:
            tokens = oauth_provider.exchange_code(code, pending.code_verifier)
            profile = oauth_provider.fetch_profile(tokens.access_token)
        except OAuthProviderError as exc:
            raise InvalidLoginStateError(str(exc)) from exc
        user_id = self._accounts.upsert_provider_user(
            provider=profile.provider,
            provider_account_id=profile.provider_account_id,
            username=profile.username,
            email=profile.email,
            display_name=profile.display_name,
            avatar_url=profile.avatar_url,
            token=tokens.refresh_token,
            expires_at=tokens.expires_at.isoformat() if tokens.expires_at is not None else None,
        )
        credentials = self._accounts.get_credentials(user_id)
        if credentials and not _may_sign_in(credentials):
            raise LoginFailedError(_LOGIN_REFUSED)
        self._start_session(user_id)
        return user_id

    def _start_session(self, username: str) -> None:
        """Add a sign-in to *username*'s session context, starting a fresh context if needed.

        A context the credentials have changed since is replaced rather than reused, so
        a sign-in after a password change never revives the ids issued before it.
        """
        context = self._sessions.get(username)
        if context is None or self.resolve_session(username) is None:
            context = self._sessions.create(username)
        context.add_session_id(secrets.token_urlsafe(32))

    def session_cookie(self, user_id: str) -> str:
        """Return a signed session cookie for *user_id*'s newest sign-in.

        A user with no live context gets a cookie naming no session, which never
        resolves.
        """
        context = self._sessions.get(user_id)
        session_id = ""
        if context is not None:
            if context.newest_session_id is None:
                context.add_session_id(secrets.token_urlsafe(32))
            session_id = context.newest_session_id or ""
        return self._signer.sign(f"{user_id}{_COOKIE_SEPARATOR}{session_id}")

    def _read_cookie(self, token: str) -> tuple[str, str] | None:
        """Return the user id and session id a cookie carries, or None if it is not ours."""
        payload = self._signer.verify(token)
        if payload is None or _COOKIE_SEPARATOR not in payload:
            return None
        user_id, session_id = payload.rsplit(_COOKIE_SEPARATOR, 1)
        return user_id, session_id

    def session_expires_in(self, token: str) -> int:
        """Return the seconds left before *token* stops working."""
        return self._signer.expires_in(token)

    def refresh_cookie(self, token: str) -> str | None:
        """Return a fresh cookie for the same sign-in as *token*, or None if it is not live.

        The new cookie carries the same session id, so signing out still ends it.
        """
        if self.resolve_cookie(token) is None:
            return None
        payload = self._signer.verify(token)
        return self._signer.sign(payload) if payload is not None else None

    def authenticate_cookie(self, token: str) -> str | None:
        """Return the user id a session cookie was signed for, or None."""
        read = self._read_cookie(token)
        return read[0] if read is not None else None

    def resolve_cookie(self, token: str) -> str | None:
        """Return the user a cookie signs in, or None when its sign-in is no longer live."""
        read = self._read_cookie(token)
        if read is None:
            return None
        user_id, session_id = read
        context = self._sessions.get(user_id)
        if context is None or not session_id or not context.has_session_id(session_id):
            return None
        return self.resolve_session(user_id)

    def sign_out(self, token: str) -> None:
        """End the sign-in a cookie carries, and the whole context once none is left."""
        read = self._read_cookie(token)
        if read is None:
            return
        user_id, session_id = read
        context = self._sessions.get(user_id)
        if context is not None and not context.discard_session_id(session_id):
            self._sessions.remove(user_id)

    def get_user(self, user_id: str) -> dict[str, object] | None:
        """Return the stored profile for *user_id*, or None."""
        return self._accounts.get_user(user_id)

    def get_user_by_id(self, user_id: str) -> dict[str, object] | None:
        """Return the stored profile for the internal id *user_id*, or None."""
        return self._accounts.get_user_by_id(user_id)

    def session_for(self, user_id: str) -> object | None:
        """Return the live SessionContext for *user_id*, possibly None (e.g. after restart)."""
        return self._sessions.get(user_id)

    def get_app_state(self, user_id: str) -> dict[str, object] | None:
        """Return the user's stored app-state row, or None."""
        return self._accounts.get_app_state(user_id)

    def set_app_state(self, user_id: str, state: dict[str, object]) -> None:
        """Upsert the user's app state as a whole."""
        self._accounts.set_app_state(user_id, state)

    def get_proofreading_language(self, user_id: str) -> str | None:
        """Return the proofreading language the user last chose, if any."""
        return self._accounts.get_proofreading_language(user_id)

    def set_proofreading_language(self, user_id: str, language: str) -> None:
        """Store the user's chosen proofreading language."""
        self._accounts.set_proofreading_language(user_id, language)

    @property
    def session_ttl_seconds(self) -> int:
        """How long a session cookie stays valid."""
        return self._signer.ttl_seconds
