"""Tests for per-user app-state endpoints: GET and PUT /api/app/state."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.controllers.app_state import get_app_state, put_app_state, set_after_hours_listener
from dockb.controllers.auth import auth_callback, auth_login, set_auth_service
from dockb.infrastructure.accounts.store import AccountStore
from dockb.infrastructure.oauth.fake import FakeOAuthProvider
from dockb.infrastructure.oauth.pending_login import PendingLoginStore
from dockb.infrastructure.session.session_cookie import SessionSigner
from dockb.infrastructure.session.session_manager import SessionManager
from dockb.passwords import pepper_from
from dockb.services.auth_service import AuthService

# The session cookie is Secure, and httpx sends a Secure cookie only over https.
HTTPS_TEST_SERVER = "https://testserver"

_SECRET = "a-server-secret"


def _make_app() -> FastAPI:
    app = FastAPI()
    app.add_api_route("/api/auth/login", auth_login, methods=["GET"])
    app.add_api_route("/callback", auth_callback, methods=["GET"])
    app.add_api_route("/api/app/state", get_app_state, methods=["GET"])
    app.add_api_route("/api/app/state", put_app_state, methods=["PUT"])
    return app


def _build_service(tmp_path) -> AuthService:
    store = AccountStore(base_dir=tmp_path, secret=_SECRET)
    pending = PendingLoginStore()
    sessions = SessionManager()
    signer = SessionSigner(_SECRET, ttl_hours=2)
    fake = FakeOAuthProvider(email="abby@example.com", display_name="Abby")
    return AuthService({"fake": fake}, pending, store, sessions, signer, pepper=pepper_from(_SECRET))


class TestAppState:  # pylint: disable=too-many-public-methods
    def setup_method(self) -> None:
        self.app = _make_app()
        self.client = TestClient(self.app, base_url=HTTPS_TEST_SERVER)

    def teardown_method(self) -> None:
        set_auth_service(None)

    def _sign_in(self, tmp_path) -> str:
        set_auth_service(_build_service(tmp_path))
        login = self.client.get("/api/auth/login", params={"provider": "fake"})
        state = login.json()["authorization_url"].split("state=")[1].split("&")[0]
        callback = self.client.get("/callback", params={"code": "the-code", "state": state})
        assert callback.status_code == 200
        return callback.cookies.get("dockb_session")

    def test_get_without_session_returns_401(self, tmp_path) -> None:
        set_auth_service(_build_service(tmp_path))
        resp = self.client.get("/api/app/state")
        assert resp.status_code == 401

    def test_get_with_no_state_returns_defaults(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        resp = self.client.get("/api/app/state")
        assert resp.status_code == 200
        assert resp.json() == {
            "last_document_id": None,
            "panel_widths": None,
            "edit_mode": None,
            "chapter_list_fields": None,
            "raw_markdown_enabled": None,
            "after_hours_start": None,
            "time_zone": None,
            "editor_font": None,
            "editor_font_size": None,
            "dialogue_quotes": None,
        }

    def test_put_then_get_round_trips(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        put = self.client.put("/api/app/state", json={"last_document_id": "doc-1", "panel_widths": {"left": 300}, "edit_mode": "wysiwyg"})
        assert put.status_code == 200
        assert put.json()["last_document_id"] == "doc-1"
        assert put.json()["panel_widths"] == {"left": 300}
        got = self.client.get("/api/app/state")
        assert got.json()["last_document_id"] == "doc-1"
        assert got.json()["panel_widths"] == {"left": 300}
        assert got.json()["edit_mode"] == "wysiwyg"

    def test_put_changes_only_the_fields_it_carries(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        self.client.put("/api/app/state", json={"last_document_id": "doc-1", "panel_widths": {"left": 300}, "edit_mode": "raw"})
        self.client.put("/api/app/state", json={"edit_mode": "wysiwyg"})
        got = self.client.get("/api/app/state")
        assert got.json()["last_document_id"] == "doc-1"
        assert got.json()["panel_widths"] == {"left": 300}
        assert got.json()["edit_mode"] == "wysiwyg"

    def test_put_null_clears_a_field(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        self.client.put("/api/app/state", json={"last_document_id": "doc-1", "edit_mode": "raw"})
        self.client.put("/api/app/state", json={"last_document_id": None})
        got = self.client.get("/api/app/state")
        assert got.json()["last_document_id"] is None
        assert got.json()["edit_mode"] == "raw"

    def test_put_then_get_round_trips_the_chapter_list_fields(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        fields = ["pov", "word_count", "percentage"]
        put = self.client.put("/api/app/state", json={"chapter_list_fields": fields})
        assert put.json()["chapter_list_fields"] == fields
        self.client.put("/api/app/state", json={"edit_mode": "raw"})
        assert self.client.get("/api/app/state").json()["chapter_list_fields"] == fields

    def test_put_then_get_round_trips_raw_markdown_enabled(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        put = self.client.put("/api/app/state", json={"raw_markdown_enabled": True})
        assert put.json()["raw_markdown_enabled"] is True
        self.client.put("/api/app/state", json={"edit_mode": "raw"})
        assert self.client.get("/api/app/state").json()["raw_markdown_enabled"] is True
        self.client.put("/api/app/state", json={"raw_markdown_enabled": False})
        assert self.client.get("/api/app/state").json()["raw_markdown_enabled"] is False

    def test_put_then_get_round_trips_the_editor_font_settings(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        offered = (
            "courier",
            "andrea-typed",
            "victoria",
            "splendid",
            "monospace",
            "jmh-typewriter",
            "alte-haas-grotesk",
            "liberation-sans",
            "latin-modern-sans",
        )
        fonts = [{"editor_font": font} for font in offered]
        sizes = [{"editor_font_size": size} for size in (8, 21, 72)]
        for setting in (*fonts, *sizes):
            put = self.client.put("/api/app/state", json=setting)
            assert put.json().items() >= setting.items()
            self.client.put("/api/app/state", json={"edit_mode": "raw"})
            assert self.client.get("/api/app/state").json().items() >= setting.items()

    def test_editor_font_settings_that_are_not_offered_are_refused(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        refused = ({"editor_font": "comic-sans"}, {"editor_font_size": 7}, {"editor_font_size": 73}, {"editor_font_size": "large"})
        for setting in refused:
            assert self.client.put("/api/app/state", json=setting).status_code == 422, setting

    def test_put_then_get_round_trips_the_dialogue_quotes_of_new_documents(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        assert self.client.put("/api/app/state", json={"dialogue_quotes": "single"}).json()["dialogue_quotes"] == "single"
        self.client.put("/api/app/state", json={"edit_mode": "raw"})
        assert self.client.get("/api/app/state").json()["dialogue_quotes"] == "single"
        assert self.client.put("/api/app/state", json={"dialogue_quotes": "triple"}).status_code == 422

    def test_an_empty_chapter_list_field_list_is_kept_as_empty(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        self.client.put("/api/app/state", json={"chapter_list_fields": []})
        assert self.client.get("/api/app/state").json()["chapter_list_fields"] == []

    def test_an_unknown_chapter_list_field_returns_422(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        resp = self.client.put("/api/app/state", json={"chapter_list_fields": ["colour"]})
        assert resp.status_code == 422

    def test_empty_put_is_accepted(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        put = self.client.put("/api/app/state", json={})
        assert put.status_code == 200
        assert put.json()["last_document_id"] is None

    def test_state_is_per_user(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        self.client.put("/api/app/state", json={"last_document_id": "doc-1"})
        store = AccountStore(base_dir=tmp_path, secret=_SECRET)
        pending = PendingLoginStore()
        sessions = SessionManager()
        signer = SessionSigner(_SECRET, ttl_hours=2)
        fake = FakeOAuthProvider(provider_account_id="fake-bob", username="bob", email="bob@example.com", display_name="Bob")
        set_auth_service(AuthService({"fake": fake}, pending, store, sessions, signer, pepper=pepper_from(_SECRET)))
        login = self.client.get("/api/auth/login", params={"provider": "fake"})
        state = login.json()["authorization_url"].split("state=")[1].split("&")[0]
        callback = self.client.get("/callback", params={"code": "the-code", "state": state})
        assert callback.status_code == 200
        got = self.client.get("/api/app/state")
        assert got.json()["last_document_id"] is None

    def test_invalid_panel_widths_type_returns_422(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        resp = self.client.put("/api/app/state", json={"panel_widths": "not-an-object"})
        assert resp.status_code == 422

    def test_put_then_get_round_trips_the_after_hours_settings(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        put = self.client.put("/api/app/state", json={"after_hours_start": "21:30", "time_zone": "Australia/Brisbane"})
        assert put.status_code == 200
        assert put.json()["after_hours_start"] == "21:30"
        self.client.put("/api/app/state", json={"edit_mode": "raw"})
        got = self.client.get("/api/app/state").json()
        assert got["after_hours_start"] == "21:30"
        assert got["time_zone"] == "Australia/Brisbane"

    def test_after_hours_settings_that_cannot_be_read_are_refused(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        refused = (
            {"after_hours_start": "24:00"},
            {"after_hours_start": "9pm"},
            {"time_zone": "Mars/Olympus"},
            {"time_zone": "../../etc/passwd"},
        )
        for body in refused:
            assert self.client.put("/api/app/state", json=body).status_code == 422, body
        assert self.client.get("/api/app/state").json()["after_hours_start"] is None

    def test_changing_the_after_hours_settings_tells_the_listener_and_other_fields_do_not(self, tmp_path) -> None:
        calls: list[str] = []
        set_after_hours_listener(lambda: calls.append("changed"))
        try:
            self._sign_in(tmp_path)
            self.client.put("/api/app/state", json={"edit_mode": "raw"})
            assert not calls
            self.client.put("/api/app/state", json={"time_zone": "Europe/London"})
            assert calls == ["changed"]
        finally:
            set_after_hours_listener(lambda: None)

    def test_put_null_clears_an_after_hours_setting(self, tmp_path) -> None:
        self._sign_in(tmp_path)
        self.client.put("/api/app/state", json={"after_hours_start": "21:30"})

        assert self.client.put("/api/app/state", json={"after_hours_start": None}).status_code == 200

        assert self.client.get("/api/app/state").json()["after_hours_start"] is None
