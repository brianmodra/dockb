"""Tests for password recovery and two-factor sign-in flows."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pyotp
import pytest

from dockb.infrastructure.accounts.store import AccountStore
from dockb.infrastructure.email.service import EmailUnavailableError
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.passwords import PasswordPolicyError, hash_password, pepper_from
from dockb.services.auth_service import (
    AuthService,
    InvalidResetTokenError,
    InvalidTwoFactorError,
    RateLimitedError,
    TooManyWrongCodesError,
    TwoFactorAlreadyEnabledError,
)

_SECRET = "a-server-secret"
_PEPPER = pepper_from(_SECRET)
_PASSWORD = "correct horse battery"


class _Clock:
    def __init__(self) -> None:
        self.now = datetime.now(timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: int) -> None:
        self.now += timedelta(seconds=seconds)


class _Email:  # pylint: disable=too-few-public-methods
    def __init__(self) -> None:
        self.password_resets: list[tuple[str, str]] = []
        self.otps: list[tuple[str, str]] = []

    def send_password_reset(self, recipient: str, token: str) -> None:
        self.password_resets.append((recipient, token))

    def send_email_otp(self, recipient: str, code: str) -> None:
        self.otps.append((recipient, code))


def _build(tmp_path, *, with_email: bool = True, account_email: str | None = "abby@example.com"):
    clock = _Clock()
    store = AccountStore(base_dir=tmp_path, secret=_SECRET)
    email = _Email() if with_email else None
    service = AuthService(
        {},
        PendingLoginStore(),
        store,
        SessionSigner(_SECRET, ttl_hours=2),
        pepper=_PEPPER,
        email_service=email,
        clock=clock,
    )
    store.create_user(
        username="abby",
        email=account_email,
        display_name="Abby",
        password_hash=hash_password(_PEPPER, _PASSWORD),
    )
    return service, store, clock, email


def _enroll_totp(service) -> str:
    enrollment = service.begin_two_factor_enrollment("abby", "totp")
    assert enrollment.secret is not None
    assert enrollment.provisioning_uri is not None
    service.confirm_two_factor_enrollment("abby", "totp", pyotp.TOTP(enrollment.secret).now())
    return enrollment.secret


def _stored_sessions(tmp_path) -> list[str]:
    """The hashes of every sign-in the database holds."""
    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        return [row[0] for row in connection.execute("SELECT id_hash FROM sessions")]


def _enroll_email(service, email) -> None:
    service.begin_two_factor_enrollment("abby", "email")
    service.confirm_two_factor_enrollment("abby", "email", email.otps[-1][1])
    # One address is sent at most one code a minute, so the next code waits that out.
    service._clock.advance(60)  # pylint: disable=protected-access


class TestTotpLogin:
    def test_password_check_returns_a_challenge_without_a_session(self, tmp_path) -> None:
        service, store, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)

        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")

        assert result.username == "abby"
        assert result.requires_two_factor
        assert result.method == "totp"
        assert result.challenge
        assert result.cookie is None
        assert not _stored_sessions(tmp_path)
        assert store.get_user("abby")["last_login_at"] is None

        sign_in = service.complete_two_factor_login(result.challenge, pyotp.TOTP(secret).now())
        assert sign_in.username == "abby"
        assert service.resolve_cookie(sign_in.cookie.token) == "abby"
        assert store.get_user("abby")["last_login_at"] is not None

    def test_wrong_code_keeps_the_challenge_usable(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")

        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(result.challenge, "not-a-code")
        assert not _stored_sessions(tmp_path)

        sign_in = service.complete_two_factor_login(result.challenge, pyotp.TOTP(secret).now())
        assert sign_in.username == "abby"
        assert service.resolve_cookie(sign_in.cookie.token) == "abby"

    def test_a_completed_challenge_cannot_be_reused(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")
        code = pyotp.TOTP(secret).now()
        service.complete_two_factor_login(result.challenge, code)

        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(result.challenge, code)

    def test_an_expired_challenge_is_refused(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")
        clock.advance(301)

        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(result.challenge, pyotp.TOTP(secret).now())


class TestEmailOtpLogin:
    def test_login_sends_a_code_and_waits_for_it(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        _enroll_email(service, email)
        email.otps.clear()

        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")

        assert result.requires_two_factor
        assert result.method == "email"
        assert result.challenge
        assert len(email.otps) == 1
        assert email.otps[-1][0] == "abby@example.com"
        assert result.cookie is None
        assert not _stored_sessions(tmp_path)

        sign_in = service.complete_two_factor_login(result.challenge, email.otps[-1][1])
        assert sign_in.username == "abby"
        assert service.resolve_cookie(sign_in.cookie.token) == "abby"

    def test_wrong_code_can_be_retried_until_the_limit(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        _enroll_email(service, email)
        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")
        code = email.otps[-1][1]

        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(result.challenge, "wrong")
        assert service.complete_two_factor_login(result.challenge, code).username == "abby"

    def test_too_many_wrong_codes_refuse_the_right_one(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        _enroll_email(service, email)
        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")
        code = email.otps[-1][1]

        for _ in range(5):
            with pytest.raises(InvalidTwoFactorError):
                service.complete_two_factor_login(result.challenge, "wrong")
        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(result.challenge, code)

    def test_an_expired_code_is_refused(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        _enroll_email(service, email)
        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")
        code = email.otps[-1][1]
        clock.advance(301)

        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(result.challenge, code)


class TestTwoFactorEnrollment:
    def test_totp_enrollment_needs_a_current_code(self, tmp_path) -> None:
        service, store, _, _ = _build(tmp_path)
        enrollment = service.begin_two_factor_enrollment("abby", "totp")
        assert enrollment.secret

        with pytest.raises(InvalidTwoFactorError):
            service.confirm_two_factor_enrollment("abby", "totp", "wrong")
        assert service.two_factor_method("abby") is None

        service.confirm_two_factor_enrollment("abby", "totp", pyotp.TOTP(enrollment.secret).now())
        assert service.two_factor_method("abby") == "totp"
        assert store.get_two_factor_state("abby")["totp_secret"] == enrollment.secret

    def test_email_enrollment_uses_the_mailed_code(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        service.begin_two_factor_enrollment("abby", "email")
        assert email.otps[-1][0] == "abby@example.com"

        service.confirm_two_factor_enrollment("abby", "email", email.otps[-1][1])
        assert service.two_factor_method("abby") == "email"

    def test_an_unknown_method_is_refused(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        with pytest.raises(ValueError):
            service.begin_two_factor_enrollment("abby", "sms")

    def test_a_stale_enrollment_is_refused(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        enrollment = service.begin_two_factor_enrollment("abby", "totp")
        assert enrollment.secret
        clock.advance(301)

        with pytest.raises(InvalidTwoFactorError):
            service.confirm_two_factor_enrollment("abby", "totp", pyotp.TOTP(enrollment.secret).now())
        assert service.two_factor_method("abby") is None

    def test_enrolling_again_while_two_factor_is_on_is_refused(self, tmp_path) -> None:
        service, store, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)

        with pytest.raises(TwoFactorAlreadyEnabledError):
            service.begin_two_factor_enrollment("abby", "totp")
        assert store.get_two_factor_state("abby")["totp_secret"] == secret

    def test_a_pending_enrollment_cannot_be_confirmed_once_two_factor_is_on(self, tmp_path) -> None:
        service, store, _, email = _build(tmp_path)
        enrollment = service.begin_two_factor_enrollment("abby", "totp")
        service.begin_two_factor_enrollment("abby", "email")
        service.confirm_two_factor_enrollment("abby", "email", email.otps[-1][1])
        assert enrollment.secret is not None

        with pytest.raises(TwoFactorAlreadyEnabledError):
            service.confirm_two_factor_enrollment("abby", "totp", pyotp.TOTP(enrollment.secret).now())
        assert store.get_two_factor_state("abby")["method"] == "email"

    def test_disabling_with_the_current_code_removes_all_two_factor_state(self, tmp_path) -> None:
        service, store, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")

        service.disable_two_factor("abby", pyotp.TOTP(secret).now())

        assert service.two_factor_method("abby") is None
        assert store.get_two_factor_state("abby")["totp_secret"] is None
        result = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")
        assert not result.requires_two_factor

    def test_disabling_keeps_the_session_signed_in(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        cookie = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").cookie
        assert cookie is not None
        secret = _enroll_totp(service)
        clock.advance(1)

        service.disable_two_factor("abby", pyotp.TOTP(secret).now())

        assert service.resolve_cookie(cookie.token) == "abby"

    def test_disabling_with_a_wrong_code_is_refused(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        _enroll_totp(service)

        with pytest.raises(InvalidTwoFactorError):
            service.disable_two_factor("abby", "000000x")
        assert service.two_factor_method("abby") == "totp"

    def test_disabling_email_two_factor_uses_a_mailed_code(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        service.begin_two_factor_enrollment("abby", "email")
        service.confirm_two_factor_enrollment("abby", "email", email.otps[-1][1])
        clock.advance(60)
        service.resend_email_otp("abby")

        service.disable_two_factor("abby", email.otps[-1][1])

        assert service.two_factor_method("abby") is None

    def test_disabling_without_two_factor_is_refused(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        with pytest.raises(InvalidTwoFactorError):
            service.disable_two_factor("abby", "123456")

    def test_unknown_account_has_no_method(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        assert service.two_factor_method("nobody") is None


class TestPasswordReset:
    def test_request_mails_a_token_but_says_nothing_for_an_unknown_email(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)

        service.request_password_reset("  ABBY@EXAMPLE.COM  ")
        service.request_password_reset("nobody@example.com")

        assert len(email.password_resets) == 1
        assert email.password_resets[0][0] == "abby@example.com"

    def test_a_valid_token_replaces_the_password_once(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        service.request_password_reset("abby@example.com")
        token = email.password_resets[0][1]

        service.reset_password(token, "a brand new password")

        assert service.login_with_password("abby", "a brand new password", client_ip="10.0.0.1").username == "abby"
        with pytest.raises(InvalidResetTokenError):
            service.reset_password(token, "another brand new password")

    def test_an_expired_token_is_refused(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        service.request_password_reset("abby@example.com")
        token = email.password_resets[0][1]
        clock.advance(86401)

        with pytest.raises(InvalidResetTokenError):
            service.reset_password(token, "a brand new password")

    @pytest.mark.parametrize("kind", ["unknown", "expired"])
    def test_a_token_that_does_not_work_costs_no_hash(self, tmp_path, monkeypatch, kind: str) -> None:
        """Hashing is slow, so anyone could otherwise keep the server busy with invented tokens."""
        service, _, clock, email = _build(tmp_path)
        service.request_password_reset("abby@example.com")
        token = email.password_resets[0][1] if kind == "expired" else "invented"
        clock.advance(86401)
        hashed: list[str] = []
        monkeypatch.setattr("dockb.services.auth_service.hash_password", lambda _pepper, password: hashed.append(password))

        with pytest.raises(InvalidResetTokenError):
            service.reset_password(token, "a brand new password")

        assert not hashed

    def test_one_address_may_try_only_so_many_resets_a_minute(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        service.request_password_reset("abby@example.com")
        token = email.password_resets[0][1]
        for _ in range(10):
            with pytest.raises(InvalidResetTokenError):
                service.reset_password("invented", "a brand new password", client_ip="10.0.0.1")

        with pytest.raises(RateLimitedError) as limited:
            service.reset_password(token, "a brand new password", client_ip="10.0.0.1")

        assert 0 < limited.value.retry_after <= 60
        clock.advance(60)
        service.reset_password(token, "a brand new password", client_ip="10.0.0.1")

    def test_one_address_trying_resets_does_not_stop_another(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        service.request_password_reset("abby@example.com")
        for _ in range(10):
            with pytest.raises(InvalidResetTokenError):
                service.reset_password("invented", "a brand new password", client_ip="10.0.0.1")

        service.reset_password(email.password_resets[0][1], "a brand new password", client_ip="10.0.0.2")

    def test_a_bad_new_password_does_not_burn_the_token(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        service.request_password_reset("abby@example.com")
        token = email.password_resets[0][1]

        with pytest.raises(PasswordPolicyError):
            service.reset_password(token, "short")
        service.reset_password(token, "a brand new password")

    def test_resetting_keeps_two_factor_so_the_new_password_still_needs_it(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        _enroll_totp(service)
        service.request_password_reset("abby@example.com")

        service.reset_password(email.password_resets[0][1], "a brand new password")

        assert service.two_factor_method("abby") == "totp"
        result = service.login_with_password("abby", "a brand new password", client_ip="10.0.0.1")
        assert result.requires_two_factor

    def test_resetting_ends_live_sessions(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        secret = _enroll_totp(service)
        challenge = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert challenge is not None
        cookie = service.complete_two_factor_login(challenge, pyotp.TOTP(secret).at(clock.now)).cookie
        service.request_password_reset("abby@example.com")
        clock.advance(1)

        service.reset_password(email.password_resets[0][1], "a brand new password")

        assert service.resolve_cookie(cookie.token) is None

    def test_resetting_ends_a_sign_in_challenge_issued_before_it(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        secret = _enroll_totp(service)
        challenge = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert challenge is not None
        service.request_password_reset("abby@example.com")

        service.reset_password(email.password_resets[0][1], "a brand new password")

        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(challenge, pyotp.TOTP(secret).at(clock.now))

    def test_resetting_cancels_a_pending_enrollment(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        enrollment = service.begin_two_factor_enrollment("abby", "totp")
        assert enrollment.secret is not None
        service.request_password_reset("abby@example.com")

        service.reset_password(email.password_resets[0][1], "a brand new password")

        with pytest.raises(InvalidTwoFactorError):
            service.confirm_two_factor_enrollment("abby", "totp", pyotp.TOTP(enrollment.secret).now())
        assert service.two_factor_method("abby") is None


class TestEmailUnavailable:
    def test_reset_needs_email_delivery(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path, with_email=False)
        with pytest.raises(EmailUnavailableError):
            service.request_password_reset("abby@example.com")

    def test_email_enrollment_needs_email_delivery(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path, with_email=False)
        with pytest.raises(EmailUnavailableError):
            service.begin_two_factor_enrollment("abby", "email")

    def test_email_factor_login_needs_email_delivery(self, tmp_path) -> None:
        service, store, _, _ = _build(tmp_path, with_email=False)
        store.set_two_factor("abby", method="email")

        with pytest.raises(EmailUnavailableError):
            service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")

    def test_email_factor_login_needs_an_account_email(self, tmp_path) -> None:
        service, store, _, _ = _build(tmp_path, account_email=None)
        store.set_two_factor("abby", method="email")

        with pytest.raises(EmailUnavailableError):
            service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1")

    def test_email_enrollment_needs_an_account_email(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path, account_email=None)

        with pytest.raises(EmailUnavailableError):
            service.begin_two_factor_enrollment("abby", "email")


class TestEnrollmentMethodBinding:  # pylint: disable=too-few-public-methods
    def test_confirming_a_different_method_is_refused(self, tmp_path) -> None:
        service, _, _, email = _build(tmp_path)
        service.begin_two_factor_enrollment("abby", "email")

        with pytest.raises(InvalidTwoFactorError):
            service.confirm_two_factor_enrollment("abby", "totp", email.otps[-1][1])
        assert service.two_factor_method("abby") is None


class TestWrongCodes:
    def test_a_login_challenge_stops_working_after_five_wrong_codes(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        challenge = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert challenge is not None
        for _ in range(4):
            with pytest.raises(InvalidTwoFactorError) as refused:
                service.complete_two_factor_login(challenge, "000000x")
            assert not isinstance(refused.value, TooManyWrongCodesError)

        with pytest.raises(TooManyWrongCodesError):
            service.complete_two_factor_login(challenge, "000000x")
        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(challenge, pyotp.TOTP(secret).now())

    def test_a_right_code_after_some_wrong_ones_still_signs_in(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        challenge = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert challenge is not None
        for _ in range(4):
            with pytest.raises(InvalidTwoFactorError):
                service.complete_two_factor_login(challenge, "000000x")

        assert service.complete_two_factor_login(challenge, pyotp.TOTP(secret).now()).username == "abby"

    def test_wrong_codes_against_disable_back_off(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        for _ in range(5):
            with pytest.raises(InvalidTwoFactorError):
                service.disable_two_factor("abby", "000000x", client_ip="10.0.0.1")

        with pytest.raises(RateLimitedError):
            service.disable_two_factor("abby", pyotp.TOTP(secret).now(), client_ip="10.0.0.1")
        assert service.two_factor_method("abby") == "totp"

    def test_one_address_may_check_at_most_sixty_codes_a_minute(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        _enroll_totp(service)
        for _ in range(60):
            with pytest.raises(InvalidTwoFactorError):
                service.complete_two_factor_login("no-such-challenge", "000000", client_ip="10.0.0.9")

        with pytest.raises(RateLimitedError):
            service.complete_two_factor_login("no-such-challenge", "000000", client_ip="10.0.0.9")
        clock.advance(61)
        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login("no-such-challenge", "000000", client_ip="10.0.0.9")


class TestTotpReplay:
    def test_a_totp_code_signs_in_only_once(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        clock.advance(30)
        code = pyotp.TOTP(secret).at(clock.now)
        first = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert first is not None
        service.complete_two_factor_login(first, code)
        second = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge

        assert second is not None
        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(second, code)

    def test_a_restart_does_not_make_a_used_code_work_again(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        code = pyotp.TOTP(secret).at(clock.now)
        first = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert first is not None
        service.complete_two_factor_login(first, code)

        restarted = AuthService(
            {},
            PendingLoginStore(),
            AccountStore(base_dir=tmp_path, secret=_SECRET),
            SessionSigner(_SECRET, ttl_hours=2),
            pepper=_PEPPER,
            clock=clock,
        )
        second = restarted.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge

        assert second is not None
        with pytest.raises(InvalidTwoFactorError):
            restarted.complete_two_factor_login(second, code)

    def test_an_older_code_is_refused_once_a_newer_one_was_used(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        clock.advance(60)
        older = pyotp.TOTP(secret).at(clock.now - timedelta(seconds=30))
        newer = pyotp.TOTP(secret).at(clock.now)
        first = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert first is not None
        service.complete_two_factor_login(first, newer)
        second = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge

        assert second is not None
        with pytest.raises(InvalidTwoFactorError):
            service.complete_two_factor_login(second, older)

    def test_the_next_code_still_works(self, tmp_path) -> None:
        service, _, clock, _ = _build(tmp_path)
        secret = _enroll_totp(service)
        clock.advance(30)
        first = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge
        assert first is not None
        service.complete_two_factor_login(first, pyotp.TOTP(secret).at(clock.now))
        clock.advance(30)
        second = service.login_with_password("abby", _PASSWORD, client_ip="10.0.0.1").challenge

        assert second is not None
        assert service.complete_two_factor_login(second, pyotp.TOTP(secret).at(clock.now)).username == "abby"


class TestEmailLimits:
    def test_an_address_is_sent_a_code_at_most_once_a_minute(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        service.begin_two_factor_enrollment("abby", "email")

        with pytest.raises(RateLimitedError):
            service.resend_email_otp("abby")
        assert len(email.otps) == 1
        clock.advance(60)
        service.resend_email_otp("abby")
        assert len(email.otps) == 2

    def test_an_address_is_sent_at_most_five_codes_an_hour(self, tmp_path) -> None:
        service, _, clock, email = _build(tmp_path)
        service.begin_two_factor_enrollment("abby", "email")
        for _ in range(4):
            clock.advance(60)
            service.resend_email_otp("abby")
        clock.advance(60)

        with pytest.raises(RateLimitedError):
            service.resend_email_otp("abby")
        assert len(email.otps) == 5

    def test_reset_requests_for_one_address_are_limited_whether_or_not_it_has_an_account(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        service.limit_email_request("abby@example.com", client_ip="10.0.0.1")
        service.limit_email_request("nobody@example.com", client_ip="10.0.0.1")

        with pytest.raises(RateLimitedError):
            service.limit_email_request(" ABBY@example.com ", client_ip="10.0.0.2")
        with pytest.raises(RateLimitedError):
            service.limit_email_request("nobody@example.com", client_ip="10.0.0.2")

    def test_one_address_may_ask_for_at_most_twenty_emails_an_hour(self, tmp_path) -> None:
        service, _, _, _ = _build(tmp_path)
        for index in range(20):
            service.limit_email_request(f"person{index}@example.com", client_ip="10.0.0.1")

        with pytest.raises(RateLimitedError):
            service.limit_email_request("someone-else@example.com", client_ip="10.0.0.1")
