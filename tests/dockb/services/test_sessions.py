"""Sign-ins kept in the account store: what ends one, and what must not."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from dockb.infrastructure.accounts.store import AccountStore, UnknownUserError
from dockb.infrastructure.oauth.fake import FakeOAuthProvider
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.passwords import hash_password, pepper_from
from dockb.services.auth_service import AuthService, SessionCookie

_SECRET = "a-server-secret"
_PEPPER = pepper_from(_SECRET)
_PASSWORD = "correct horse battery"
_PASSWORD_HASH = hash_password(_PEPPER, _PASSWORD)
_COOKIE_HOURS = 2
_COOKIE_SECONDS = _COOKIE_HOURS * 3600
_LIFETIME = timedelta(days=30)


class _Clock:
    """The service's time. The cookie's own signature is timed by the real clock."""

    def __init__(self) -> None:
        self.now = datetime.now(timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, elapsed: timedelta) -> None:
        self.now += elapsed


class _Server:
    """One run of the server. Another on the same directory is the server restarted."""

    def __init__(self, base_dir: Path, clock: _Clock) -> None:
        self.store = AccountStore(base_dir=base_dir, secret=_SECRET)
        self.signer = SessionSigner(_SECRET, ttl_hours=_COOKIE_HOURS)
        self.auth = AuthService({}, PendingLoginStore(), self.store, self.signer, pepper=_PEPPER, clock=clock)

    def add_account(self, username: str) -> None:
        self.store.create_user(username, email=None, display_name=username, password_hash=_PASSWORD_HASH)

    def sign_in(self, username: str = "abby") -> SessionCookie:
        cookie = self.auth.login_with_password(username, _PASSWORD, client_ip="10.0.0.1").cookie
        assert cookie is not None
        return cookie


@pytest.fixture(name="clock")
def fixture_clock() -> _Clock:
    return _Clock()


@pytest.fixture(name="server")
def fixture_server(tmp_path, clock) -> _Server:
    server = _Server(tmp_path, clock)
    server.add_account("abby")
    return server


def _rows(tmp_path: Path) -> list[dict[str, Any]]:
    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM sessions ORDER BY created_at")]


class TestRestart:
    def test_a_restart_keeps_every_device_signed_in(self, server, tmp_path, clock) -> None:
        laptop, phone = server.sign_in(), server.sign_in()

        restarted = _Server(tmp_path, clock)

        assert restarted.auth.resolve_cookie(laptop.token) == "abby"
        assert restarted.auth.resolve_cookie(phone.token) == "abby"

    def test_a_sign_out_before_a_restart_stays_signed_out_after_it(self, server, tmp_path, clock) -> None:
        cookie = server.sign_in()
        server.auth.sign_out(cookie.token)

        assert _Server(tmp_path, clock).auth.resolve_cookie(cookie.token) is None

    def test_a_block_made_while_the_server_was_down_ends_the_session(self, server, tmp_path, clock) -> None:
        cookie = server.sign_in()
        server.store.block_user("abby")
        server.store.unblock_user("abby")

        assert _Server(tmp_path, clock).auth.resolve_cookie(cookie.token) is None


class TestSeparateSignIns:
    def test_signing_out_leaves_the_other_devices_signed_in(self, server) -> None:
        laptop, phone = server.sign_in(), server.sign_in()

        server.auth.sign_out(laptop.token)

        assert server.auth.resolve_cookie(laptop.token) is None
        assert server.auth.resolve_cookie(phone.token) == "abby"

    def test_each_cookie_signs_in_its_own_account(self, server) -> None:
        server.add_account("bob")
        abby, bob = server.sign_in("abby"), server.sign_in("bob")

        assert server.auth.resolve_cookie(abby.token) == "abby"
        assert server.auth.resolve_cookie(bob.token) == "bob"

    @pytest.mark.parametrize("token", ["", "garbage"])
    def test_signing_out_a_cookie_that_is_not_ours_does_nothing(self, server, token: str) -> None:
        cookie = server.sign_in()
        server.auth.sign_out(token)
        assert server.auth.resolve_cookie(cookie.token) == "abby"

    def test_a_rename_at_the_provider_keeps_the_sign_in_with_its_account(self, tmp_path) -> None:
        store = AccountStore(base_dir=tmp_path, secret=_SECRET)
        signer = SessionSigner(_SECRET, ttl_hours=_COOKIE_HOURS)

        def sign_in_as(username: str) -> tuple[AuthService, SessionCookie]:
            provider = FakeOAuthProvider(provider_account_id="acct-1", username=username, email=None)
            auth = AuthService({"fake": provider}, PendingLoginStore(), store, signer, pepper=_PEPPER)
            state = auth.begin_login("fake").split("state=")[1].split("&")[0]
            return auth, auth.complete_login(state, "code").cookie

        _, before = sign_in_as("abby")
        auth, _ = sign_in_as("abigail")
        store.create_user("abby", email=None, display_name="Somebody else")

        assert auth.resolve_cookie(before.token) == "abigail"


class TestAbsoluteLimit:
    def test_a_sign_in_works_until_thirty_days_after_it_began(self, server, clock) -> None:
        cookie = server.sign_in()

        clock.advance(_LIFETIME - timedelta(seconds=1))
        assert server.auth.resolve_cookie(cookie.token) == "abby"
        clock.advance(timedelta(seconds=1))
        assert server.auth.resolve_cookie(cookie.token) is None

    def test_refreshing_does_not_move_the_limit(self, server, clock) -> None:
        cookie = server.sign_in()
        clock.advance(_LIFETIME - timedelta(minutes=10))

        refreshed = server.auth.refresh_cookie(cookie.token)

        assert refreshed is not None
        assert refreshed.expires_in == 600
        assert server.auth.session_expires_in(refreshed.token) == 600
        clock.advance(timedelta(minutes=10))
        assert server.auth.resolve_cookie(refreshed.token) is None
        assert server.auth.refresh_cookie(refreshed.token) is None


class TestRefresh:
    def test_a_new_cookie_lasts_the_configured_time(self, server) -> None:
        cookie = server.sign_in()
        assert cookie.expires_in == _COOKIE_SECONDS
        assert _COOKIE_SECONDS - 5 <= server.auth.session_expires_in(cookie.token) <= _COOKIE_SECONDS

    def test_it_records_when_the_sign_in_was_last_seen(self, server, tmp_path, clock) -> None:
        cookie = server.sign_in()
        clock.advance(timedelta(minutes=55))

        server.auth.refresh_cookie(cookie.token)

        (row,) = _rows(tmp_path)
        assert datetime.fromisoformat(row["last_seen_at"]) == clock.now
        assert datetime.fromisoformat(row["created_at"]) == clock.now - timedelta(minutes=55)

    def test_an_ordinary_request_writes_nothing(self, server, tmp_path, clock) -> None:
        cookie = server.sign_in()
        before = _rows(tmp_path)
        clock.advance(timedelta(minutes=5))

        server.auth.resolve_cookie(cookie.token)

        assert _rows(tmp_path) == before

    def test_a_signed_out_cookie_cannot_be_refreshed(self, server) -> None:
        cookie = server.sign_in()
        server.auth.sign_out(cookie.token)
        assert server.auth.refresh_cookie(cookie.token) is None
        assert server.auth.session_expires_in(cookie.token) == 0


class TestStorage:
    def test_the_database_does_not_hold_what_the_cookie_carries(self, server, tmp_path) -> None:
        cookie = server.sign_in()
        session_id = server.signer.verify(cookie.token)

        (row,) = _rows(tmp_path)
        assert session_id
        assert session_id not in row.values()
        assert server.auth.resolve_cookie(server.signer.sign(row["id_hash"])) is None

    def test_erasing_an_account_erases_its_sign_ins(self, server, tmp_path) -> None:
        server.sign_in()
        with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("DELETE FROM users")
            connection.commit()
        assert not _rows(tmp_path)

    def test_a_sign_in_to_an_unknown_account_is_refused(self, server) -> None:
        with pytest.raises(UnknownUserError):
            server.store.add_session("nobody", id_hash="h", created_at="a", expires_at="b")

    @pytest.mark.usefixtures("server")
    def test_a_database_from_before_sessions_gains_the_table(self, tmp_path, clock) -> None:
        with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
            connection.execute("DROP TABLE sessions")
            connection.execute("PRAGMA user_version = 19")
            connection.commit()

        upgraded = _Server(tmp_path, clock)

        assert upgraded.auth.resolve_cookie(upgraded.sign_in().token) == "abby"


class TestForgettingEndedSessions:
    def test_a_sign_in_past_its_limit_is_deleted(self, server, tmp_path, clock) -> None:
        cookie = server.sign_in()
        clock.advance(_LIFETIME - timedelta(minutes=10))
        server.auth.refresh_cookie(cookie.token)

        clock.advance(timedelta(minutes=9))
        server.auth.forget_ended_sessions()
        assert len(_rows(tmp_path)) == 1

        clock.advance(timedelta(minutes=1))
        server.auth.forget_ended_sessions()
        assert not _rows(tmp_path)

    def test_a_sign_in_idle_for_a_whole_cookie_lifetime_is_deleted(self, server, tmp_path, clock) -> None:
        server.sign_in()

        clock.advance(timedelta(seconds=_COOKIE_SECONDS - 1))
        server.auth.forget_ended_sessions()
        assert len(_rows(tmp_path)) == 1

        clock.advance(timedelta(seconds=1))
        server.auth.forget_ended_sessions()
        assert not _rows(tmp_path)

    def test_a_refreshed_sign_in_is_kept(self, server, clock) -> None:
        cookie = server.sign_in()
        clock.advance(timedelta(seconds=_COOKIE_SECONDS - 1))
        refreshed = server.auth.refresh_cookie(cookie.token)
        assert refreshed is not None
        clock.advance(timedelta(seconds=_COOKIE_SECONDS - 1))

        server.auth.forget_ended_sessions()

        assert server.auth.resolve_cookie(refreshed.token) == "abby"

    def test_signing_in_deletes_the_ended_ones(self, server, tmp_path, clock) -> None:
        server.sign_in()
        clock.advance(timedelta(days=1))

        server.sign_in()

        assert len(_rows(tmp_path)) == 1
