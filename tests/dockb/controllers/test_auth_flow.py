"""Tests for the auth routes: login URL endpoint and loopback callback page."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.controllers.auth import (
    auth_callback,
    auth_config,
    auth_login,
    auth_me,
    set_auth_service,
)
from dockb.infrastructure.accounts.store import AccountStore
from dockb.infrastructure.oauth.fake import FakeOAuthProvider
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.passwords import pepper_from
from dockb.services.auth_service import AuthService

_SECRET = "a-server-secret"


def _make_app() -> FastAPI:
    app = FastAPI()

    app.add_api_route("/api/auth/login", auth_login, methods=["GET"])
    app.add_api_route("/api/auth/config", auth_config, methods=["GET"])
    app.add_api_route("/callback", auth_callback, methods=["GET"])
    app.add_api_route("/api/auth/me", auth_me, methods=["GET"])
    return app


def _build_service(tmp_path) -> AuthService:
    store = AccountStore(base_dir=tmp_path, secret=_SECRET)
    pending = PendingLoginStore()
    signer = SessionSigner(_SECRET, ttl_hours=2)
    fake = FakeOAuthProvider(email="abby@example.com", display_name="Abby")
    return AuthService({"fake": fake}, pending, store, signer, pepper=pepper_from(_SECRET))


def _build_password_only_service(tmp_path) -> AuthService:
    """No OAuth provider configured: password is the only way in."""
    store = AccountStore(base_dir=tmp_path, secret=_SECRET)
    pending = PendingLoginStore()
    signer = SessionSigner(_SECRET, ttl_hours=2)
    return AuthService({}, pending, store, signer, pepper=pepper_from(_SECRET))


class TestLoginEndpoint:
    def setup_method(self) -> None:
        self.app = _make_app()
        self.client = TestClient(self.app)

    def teardown_method(self) -> None:
        set_auth_service(None)

    def test_login_returns_consent_url(self, tmp_path) -> None:
        set_auth_service(_build_service(tmp_path))
        resp = self.client.get("/api/auth/login", params={"provider": "fake"})
        assert resp.status_code == 200
        url = resp.json()["authorization_url"]
        assert url.startswith("https://fake.example/authorize?")
        assert "state=" in url

    def test_login_unknown_provider_returns_400(self, tmp_path) -> None:
        set_auth_service(_build_service(tmp_path))
        resp = self.client.get("/api/auth/login", params={"provider": "myspace"})
        assert resp.status_code == 400

    def test_login_without_service_returns_400(self) -> None:
        set_auth_service(None)
        resp = self.client.get("/api/auth/login", params={"provider": "fake"})
        assert resp.status_code == 503


class TestCallbackEndpoint:
    def setup_method(self) -> None:
        self.app = _make_app()
        self.client = TestClient(self.app)

    def teardown_method(self) -> None:
        set_auth_service(None)

    def _login_url_state(self, tmp_path) -> str:
        set_auth_service(_build_service(tmp_path))
        resp = self.client.get("/api/auth/login", params={"provider": "fake"})
        url = resp.json()["authorization_url"]
        return url.split("state=")[1].split("&")[0]

    def test_callback_sets_httponly_session_cookie(self, tmp_path) -> None:
        state = self._login_url_state(tmp_path)
        resp = self.client.get("/callback", params={"code": "the-code", "state": state})
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        assert "signed in" in resp.text.lower()
        set_cookie = resp.headers["set-cookie"]
        assert "dockb_session=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "Secure" in set_cookie
        assert "Path=/api" in set_cookie
        assert "Max-Age=7200;" in set_cookie

    def test_callback_with_bad_state_shows_error_no_cookie(self, tmp_path) -> None:
        self._login_url_state(tmp_path)
        resp = self.client.get("/callback", params={"code": "the-code", "state": "forged"})
        assert resp.status_code == 200
        assert "sign-in failed" in resp.text.lower()
        assert "set-cookie" not in resp.headers

    @pytest.mark.parametrize("ended_by", ["block_user", "soft_delete_user"])
    def test_callback_refuses_an_account_that_may_not_sign_in(self, tmp_path, ended_by: str) -> None:
        state = self._login_url_state(tmp_path)
        self.client.get("/callback", params={"code": "the-code", "state": state})
        getattr(AccountStore(base_dir=tmp_path, secret=_SECRET), ended_by)("fake-user")

        state = self._login_url_state(tmp_path)
        resp = self.client.get("/callback", params={"code": "the-code", "state": state})

        assert resp.status_code == 200
        assert "sign-in failed" in resp.text.lower()
        assert "this account cannot sign in" in resp.text.lower()
        assert "set-cookie" not in resp.headers

    @pytest.mark.parametrize(("username", "email"), [("fake-user", None), ("abby", "abby@example.com")])
    def test_callback_refuses_a_name_or_address_another_account_holds(self, tmp_path, username: str, email: str | None) -> None:
        AccountStore(base_dir=tmp_path, secret=_SECRET).create_user(username, email=email, display_name="Abby")
        state = self._login_url_state(tmp_path)

        resp = self.client.get("/callback", params={"code": "the-code", "state": state})

        assert resp.status_code == 200
        assert "sign-in failed" in resp.text.lower()
        assert "already in use" in resp.text.lower()
        assert "set-cookie" not in resp.headers

    def test_callback_escapes_provider_error_text(self, tmp_path) -> None:
        state = self._login_url_state(tmp_path)
        resp = self.client.get("/callback", params={"code": "", "state": state, "error": "<script>alert(1)</script>"})
        assert resp.status_code == 200
        assert "<script>alert(1)</script>" not in resp.text
        assert "&lt;script&gt;" in resp.text

    def test_callback_with_provider_error_shows_error_no_cookie(self, tmp_path) -> None:
        state = self._login_url_state(tmp_path)
        resp = self.client.get("/callback", params={"code": "", "state": state, "error": "access_denied"})
        assert resp.status_code == 200
        assert "sign-in failed" in resp.text.lower()
        assert "access_denied" in resp.text
        assert "set-cookie" not in resp.headers


class TestMeEndpoint:
    def setup_method(self) -> None:
        self.app = _make_app()
        self.client = TestClient(self.app)

    def teardown_method(self) -> None:
        set_auth_service(None)

    def _authenticated_cookie(self, tmp_path) -> str:
        set_auth_service(_build_service(tmp_path))
        login = self.client.get("/api/auth/login", params={"provider": "fake"})
        state = login.json()["authorization_url"].split("state=")[1].split("&")[0]
        callback = self.client.get("/callback", params={"code": "the-code", "state": state})
        return callback.cookies.get("dockb_session")

    def test_me_without_cookie_returns_401(self, tmp_path) -> None:
        set_auth_service(_build_service(tmp_path))
        resp = self.client.get("/api/auth/me")
        assert resp.status_code == 401

    def test_me_returns_profile(self, tmp_path) -> None:
        cookie = self._authenticated_cookie(tmp_path)
        self.client.cookies.set("dockb_session", cookie)
        resp = self.client.get("/api/auth/me")
        assert resp.status_code == 200
        user = resp.json()["user"]
        assert user["email"] == "abby@example.com"
        assert user["display_name"] == "Abby"
        assert user["avatar_url"]

    def test_me_returns_username_of_authenticated_user(self, tmp_path) -> None:
        cookie = self._authenticated_cookie(tmp_path)
        self.client.cookies.set("dockb_session", cookie)
        resp = self.client.get("/api/auth/me")
        assert resp.status_code == 200
        assert resp.json()["user"]["username"] == "fake-user"

    def test_a_restart_keeps_the_user_signed_in(self, tmp_path) -> None:
        cookie = self._authenticated_cookie(tmp_path)
        set_auth_service(_build_service(tmp_path))
        self.client.cookies.set("dockb_session", cookie)
        resp = self.client.get("/api/auth/me")
        assert resp.status_code == 200
        assert resp.json()["user"]["username"] == "fake-user"

    def test_me_with_tampered_cookie_returns_401(self, tmp_path) -> None:
        self._authenticated_cookie(tmp_path)
        self.client.cookies.set("dockb_session", "forged-session")
        resp = self.client.get("/api/auth/me")
        assert resp.status_code == 401

    def test_me_with_a_valid_signature_but_no_stored_session_returns_401(self, tmp_path) -> None:
        set_auth_service(_build_service(tmp_path))
        self.client.cookies.set("dockb_session", SessionSigner(_SECRET, ttl_hours=2).sign("never-issued"))
        resp = self.client.get("/api/auth/me")
        assert resp.status_code == 401

    def test_me_without_cookie_returns_401_with_no_provider(self, tmp_path, monkeypatch) -> None:
        """Having no OAuth provider is a password deployment, not a way past the gate.

        The OS username is set deliberately: it used to be the identity handed to an
        anonymous caller, so it must not be one any more.
        """
        monkeypatch.setenv("USER", "dave")
        set_auth_service(_build_password_only_service(tmp_path))
        assert self.client.get("/api/auth/me").status_code == 401

    def test_me_without_cookie_returns_401_with_a_provider(self, tmp_path) -> None:
        set_auth_service(_build_service(tmp_path))
        assert self.client.get("/api/auth/me").status_code == 401


class TestConfigEndpoint:
    def setup_method(self) -> None:
        self.app = _make_app()
        self.client = TestClient(self.app)

    def teardown_method(self) -> None:
        set_auth_service(None)

    def test_config_reports_oauth_login_when_providers_configured(self, tmp_path) -> None:
        set_auth_service(_build_service(tmp_path))
        resp = self.client.get("/api/auth/config")
        assert resp.status_code == 200
        assert resp.json() == {"login_required": True, "providers": ["fake"]}

    def test_config_still_requires_login_without_providers(self, tmp_path) -> None:
        set_auth_service(_build_password_only_service(tmp_path))
        resp = self.client.get("/api/auth/config")
        assert resp.status_code == 200
        assert resp.json() == {"login_required": True, "providers": []}

    def test_config_without_service_still_requires_login(self) -> None:
        """An unwired service must show the gate, not open the editor onto a dead login."""
        resp = self.client.get("/api/auth/config")
        assert resp.status_code == 200
        assert resp.json() == {"login_required": True, "providers": []}


class TestPasswordOnlyDeployment:
    def setup_method(self) -> None:
        self.app = _make_app()
        self.client = TestClient(self.app)

    def teardown_method(self) -> None:
        set_auth_service(None)

    def test_login_endpoint_returns_400_for_an_unconfigured_provider(self, tmp_path) -> None:
        set_auth_service(_build_password_only_service(tmp_path))
        resp = self.client.get("/api/auth/login", params={"provider": "google"})
        assert resp.status_code == 400
