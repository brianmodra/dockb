"""Tests for the administrator's usage routes, over a real account store."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dockb.app_factory import create_app
from dockb.controllers.admin import set_usage_report_service
from dockb.controllers.auth import get_current_admin, set_auth_service
from dockb.infrastructure.accounts.model_usage import ModelUsage, TokenCounts, UsagePurpose
from dockb.infrastructure.accounts.store import AccountStore
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.passwords import hash_password, pepper_from
from dockb.services.auth_service import AuthService
from dockb.services.usage_report import UsageReportService

_SECRET = "a-server-secret"
_PASSWORD = "correct horse battery"
_JUNE = {"start": "2026-06-01T00:00:00+10:00", "end": "2026-07-01T00:00:00+10:00"}
_NO_COUNTS = {"calls": 0, "timed_out": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
_ONE_CALL = {"calls": 1, "timed_out": 0, "input_tokens": 100, "cached_tokens": 40, "output_tokens": 10, "reasoning_tokens": 3}


@pytest.fixture(name="store")
def _store(tmp_path) -> AccountStore:
    store = AccountStore(base_dir=tmp_path, secret=_SECRET)
    store.create_user("abby", email="abby@example.com", display_name="Abby", password_hash=hash_password(pepper_from(_SECRET), _PASSWORD))
    return store


@pytest.fixture(name="client")
def _client(store: AccountStore) -> Iterator[TestClient]:
    """The app as an administrator uses it, without the sign-in."""
    set_usage_report_service(UsageReportService(store))
    app = create_app()
    app.dependency_overrides[get_current_admin] = lambda: "abby"
    yield TestClient(app)
    set_usage_report_service(None)


def _account_id(store: AccountStore, username: str = "abby") -> str:
    user = store.get_user(username)
    assert user is not None
    return str(user["id"])


def _call(store: AccountStore, account_id: str, purpose: UsagePurpose = UsagePurpose.CHAT) -> None:
    store.add_model_usage(
        ModelUsage(
            occurred_at=datetime(2026, 6, 15, 23, 30, tzinfo=timezone.utc),
            account_id=account_id,
            purpose=purpose,
            model="gpt-5.4",
            service_tier="flex",
            tokens=TokenCounts(100, 40, 10, 3),
        )
    )


@pytest.mark.parametrize("path", ["/api/admin/usage", "/api/admin/usage/filters"])
def test_only_a_signed_in_administrator_reaches_a_route(store: AccountStore, path: str) -> None:
    signer = SessionSigner(_SECRET, ttl_hours=2)
    set_auth_service(AuthService({}, PendingLoginStore(), store, signer, pepper=pepper_from(_SECRET)))
    set_usage_report_service(UsageReportService(store))
    try:
        # The session cookie is Secure, and httpx sends a Secure cookie only over https.
        client = TestClient(create_app(), base_url="https://testserver")
        signed_out = client.get(path, params=_JUNE)
        client.post("/api/auth/login/password", json={"username": "abby", "password": _PASSWORD})
        without_the_role = client.get(path, params=_JUNE)
        store.set_admin("abby", True)
        administrator = client.get(path, params=_JUNE)
    finally:
        set_auth_service(None)
        set_usage_report_service(None)

    assert (signed_out.status_code, signed_out.json()) == (401, {"detail": "not_authenticated"})
    assert (without_the_role.status_code, without_the_role.json()) == (403, {"detail": "admin_required"})
    assert administrator.status_code == 200


def test_the_filters_are_every_account_and_every_purpose(client: TestClient, store: AccountStore) -> None:
    store.create_user("zoe", email="zoe@example.com", display_name="Zoe")
    store.soft_delete_user("zoe")

    assert client.get("/api/admin/usage/filters").json() == {
        "accounts": [
            {"id": _account_id(store), "username": "abby", "deleted": False},
            {"id": _account_id(store, "zoe"), "username": "zoe", "deleted": True},
        ],
        "purposes": ["chat", "pov", "attribution", "pronouns", "mention-judge", "passage-index", "passage-embedding", "voice"],
    }


def test_a_row_carries_its_group_and_its_counts(client: TestClient, store: AccountStore) -> None:
    _call(store, _account_id(store))

    response = client.get(
        "/api/admin/usage", params={**_JUNE, "group_by": ["account", "purpose", "model", "tier", "hour"], "time_zone": "Australia/Brisbane"}
    )

    group = {
        "time": "2026-06-16T09:00+10:00",
        "account_id": _account_id(store),
        "username": "abby",
        "purpose": "chat",
        "model": "gpt-5.4",
        "service_tier": "flex",
    }
    assert response.json() == {"rows": [{**group, **_ONE_CALL}], "total": _ONE_CALL}


def test_a_field_the_report_is_not_grouped_by_is_null(client: TestClient, store: AccountStore) -> None:
    _call(store, "erased")

    (row,) = client.get("/api/admin/usage", params={**_JUNE, "group_by": "account"}).json()["rows"]

    no_group = dict.fromkeys(["time", "username", "purpose", "model", "service_tier"])
    assert row == {**no_group, "account_id": "erased", **_ONE_CALL}


def test_a_period_without_usage_answers_no_rows_and_zeros(client: TestClient) -> None:
    assert client.get("/api/admin/usage", params={**_JUNE, "group_by": "account"}).json() == {"rows": [], "total": _NO_COUNTS}


@pytest.mark.parametrize(
    ("filters", "calls"),
    [
        ({}, 4),
        ({"account_id": "a"}, 2),
        ({"account_id": ["a", "b"]}, 4),
        ({"purpose": "chat"}, 2),
        ({"account_id": ["a", "b"], "purpose": ["chat", "pov"]}, 4),
        ({"account_id": "a", "purpose": "pov"}, 1),
        ({"account_id": "nobody"}, 0),
    ],
)
def test_the_filters_limit_the_report(client: TestClient, store: AccountStore, filters: dict[str, Any], calls: int) -> None:
    for account_id in ("a", "b"):
        for purpose in (UsagePurpose.CHAT, UsagePurpose.POV):
            _call(store, account_id, purpose)

    assert client.get("/api/admin/usage", params={**_JUNE, **filters}).json()["total"]["calls"] == calls


@pytest.mark.parametrize(
    "changes",
    [
        {"start": None},
        {"end": None},
        {"start": "2026-06-01T00:00:00"},
        {"end": "2026-07-01"},
        {"start": "yesterday"},
        {"end": _JUNE["start"]},
        {"end": "2026-05-01T00:00:00+10:00"},
        {"purpose": "poetry"},
        {"purpose": ["chat", "poetry"]},
        {"group_by": "week"},
        {"group_by": ["day", "month"], "time_zone": "UTC"},
        {"group_by": "day"},
        {"group_by": "day", "time_zone": "Mars/Olympus"},
        {"group_by": "day", "time_zone": "../../etc/passwd"},
        {"group_by": "day", "time_zone": ""},
        {"group_by": "day", "time_zone": "America"},
        {"time_zone": "Mars/Olympus"},
    ],
)
def test_a_request_that_cannot_be_answered_is_refused(client: TestClient, changes: dict[str, Any]) -> None:
    params = {name: value for name, value in {**_JUNE, **changes}.items() if value is not None}

    assert client.get("/api/admin/usage", params=params).status_code == 422


def test_the_widest_possible_period_can_be_asked_for(client: TestClient, store: AccountStore) -> None:
    _call(store, "a")
    ever = {"start": "0001-01-01T00:00:00+10:00", "end": "9999-12-31T23:59:59-10:00"}

    assert client.get("/api/admin/usage", params=ever).json()["total"]["calls"] == 1


@pytest.mark.parametrize("path", ["/api/admin/usage", "/api/admin/usage/filters"])
def test_a_server_without_an_account_store_says_so(client: TestClient, path: str) -> None:
    set_usage_report_service(None)

    response = client.get(path, params=_JUNE)

    assert (response.status_code, response.json()) == (503, {"detail": "usage_report_unavailable"})
