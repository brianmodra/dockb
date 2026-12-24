"""The check that admits administrators only, and what a session says about the role.

No real route needs the role yet, so the check is driven through routes this test adds to the app.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pyotp
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from dockb.app_factory import create_app
from dockb.controllers.auth import get_current_admin, get_owner, set_auth_service
from dockb.infrastructure.accounts.store import AccountStore
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.infrastructure.session.session_manager import SessionManager
from dockb.passwords import hash_password, pepper_from
from dockb.services.auth_service import AuthService

_SECRET = "a-server-secret"
_PASSWORD = "correct horse battery"


@pytest.fixture(name="store")
def _store(tmp_path) -> AccountStore:
    store = AccountStore(base_dir=tmp_path, secret=_SECRET)
    for username in ("abby", "brian"):
        store.create_user(
            username,
            email=f"{username}@example.com",
            display_name=username.title(),
            password_hash=hash_password(pepper_from(_SECRET), _PASSWORD),
        )
    return store


@pytest.fixture(name="client")
def _client(store: AccountStore) -> Iterator[TestClient]:
    signer = SessionSigner(_SECRET, ttl_hours=2)
    set_auth_service(AuthService({}, PendingLoginStore(), store, SessionManager(), signer, pepper=pepper_from(_SECRET)))
    app = create_app()

    @app.get("/api/test/admin-only")
    def admin_only(user: str = Depends(get_current_admin)) -> dict[str, str]:
        return {"user": user}

    @app.get("/api/test/owner")
    def owner(account_id: str = Depends(get_owner)) -> dict[str, str]:
        return {"owner": account_id}

    # The session cookie is Secure, and httpx sends a Secure cookie only over https.
    yield TestClient(app, base_url="https://testserver")
    set_auth_service(None)


def _sign_in(client: TestClient) -> dict[str, Any]:
    response = client.post("/api/auth/login/password", json={"username": "abby", "password": _PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()


def _admin_only(client: TestClient) -> tuple[int, Any]:
    response = client.get("/api/test/admin-only")
    return response.status_code, response.json()


def test_a_caller_who_is_not_signed_in_is_asked_to_sign_in(client: TestClient) -> None:
    assert _admin_only(client) == (401, {"detail": "not_authenticated"})


def test_an_account_without_the_role_is_refused(client: TestClient, store: AccountStore) -> None:
    store.set_admin("brian", True)
    _sign_in(client)

    assert _admin_only(client) == (403, {"detail": "admin_required"})


def test_an_administrator_is_let_in(client: TestClient, store: AccountStore) -> None:
    store.set_admin("abby", True)
    _sign_in(client)

    assert _admin_only(client) == (200, {"user": "abby"})


def test_the_role_is_read_on_every_request_of_a_live_session(client: TestClient, store: AccountStore) -> None:
    _sign_in(client)

    statuses = [_admin_only(client)[0]]
    for is_admin in (True, False, True):
        store.set_admin("abby", is_admin)
        statuses.append(_admin_only(client)[0])

    assert statuses == [403, 200, 403, 200]


def test_an_administrator_on_a_temporary_password_must_change_it_first(client: TestClient, store: AccountStore) -> None:
    store.set_admin("abby", True)
    store.set_password_hash("abby", hash_password(pepper_from(_SECRET), _PASSWORD), must_change_password=True)
    _sign_in(client)

    assert _admin_only(client) == (403, {"detail": "password_change_required"})


def test_a_blocked_administrator_is_signed_out(client: TestClient, store: AccountStore) -> None:
    store.set_admin("abby", True)
    _sign_in(client)
    store.block_user("abby")

    assert _admin_only(client)[0] == 401


def test_an_administrators_manuscript_requests_stay_scoped_to_their_own_account(client: TestClient, store: AccountStore) -> None:
    store.set_admin("abby", True)
    _sign_in(client)
    abby = store.get_user("abby")
    assert abby is not None

    assert client.get("/api/test/owner").json() == {"owner": abby["id"]}


@pytest.mark.parametrize("is_admin", [True, False])
def test_signing_in_and_me_say_whether_the_account_is_an_administrator(client: TestClient, store: AccountStore, is_admin: bool) -> None:
    store.set_admin("abby", is_admin)

    assert _sign_in(client)["is_admin"] is is_admin
    assert client.get("/api/auth/me").json()["is_admin"] is is_admin


def test_the_role_is_told_only_after_the_second_factor(client: TestClient, store: AccountStore) -> None:
    secret = pyotp.random_base32()
    store.set_admin("abby", True)
    store.set_two_factor("abby", method="totp", totp_secret=secret)

    challenge = _sign_in(client)
    verified = client.post("/api/auth/2fa/verify", json={"challenge": challenge["challenge"], "code": pyotp.TOTP(secret).now()})

    assert "is_admin" not in challenge
    assert verified.json()["is_admin"] is True
