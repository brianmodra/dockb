"""Tests for application factory and composition root.

``create_app`` builds a FastAPI instance with all routers and middleware.
``wire`` connects repositories, services, and route handlers at startup.
"""

# pylint: disable=unused-argument,too-few-public-methods

from __future__ import annotations

import contextlib
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _as_a_signed_in_user():
    """Let a test reach a gated manuscript route.

    The manuscript routers require the session identity. These tests are about
    middleware and timing, not authentication, so the gate is overridden rather
    than satisfied with a real login.
    """
    from fastapi.testclient import TestClient

    from dockb.app_factory import create_app
    from dockb.controllers.auth import get_current_user, get_owner

    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: "abby"
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    with TestClient(app) as client:
        yield client


class TestCreateApp:
    """create_app returns a fully configured FastAPI instance."""

    def test_returns_fastapi(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        from fastapi import FastAPI

        assert isinstance(app, FastAPI)

    def test_has_gzip_middleware(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        from fastapi.middleware.gzip import GZipMiddleware

        middleware_classes = [m.cls for m in app.user_middleware]
        assert GZipMiddleware in middleware_classes

    def test_registers_no_cors_middleware(self) -> None:
        """The editor is served from the backend, so it is same-origin with the API.

        A CORS middleware here would only re-admit cross-origin callers — the
        `null` origin of a `file://` page above all, which could then read the
        API as the signed-in user.
        """
        from dockb.app_factory import create_app

        app = create_app()
        from fastapi.middleware.cors import CORSMiddleware

        assert CORSMiddleware not in [m.cls for m in app.user_middleware]

    def test_the_null_file_origin_gets_no_cors_grant(self) -> None:
        from fastapi.testclient import TestClient

        from dockb.app_factory import create_app

        client = TestClient(create_app())
        response = client.get("/api/auth/login", headers={"Origin": "null"})
        assert "access-control-allow-origin" not in response.headers
        assert response.headers.get("access-control-allow-credentials") is None

    def test_a_request_that_gets_no_database_connection_is_told_to_try_again(self) -> None:
        from fastapi.testclient import TestClient
        from neo4j.exceptions import ConnectionAcquisitionTimeoutError

        from dockb.app_factory import create_app
        from dockb.controllers.auth import get_current_user, get_owner
        from dockb.controllers.chapters import get_ch_service

        service = MagicMock()
        service.list_by_document.side_effect = ConnectionAcquisitionTimeoutError("pool full at bolt://db:7687")
        app = create_app()
        app.dependency_overrides[get_current_user] = lambda: "writer"
        app.dependency_overrides[get_owner] = lambda: "acct-1"
        app.dependency_overrides[get_ch_service] = lambda: service
        response = TestClient(app).get("/api/chapters", params={"document": "d1"})
        assert response.status_code == 503
        assert response.json() == {"detail": "database_busy"}
        assert int(response.headers["retry-after"]) > 0

    def test_all_crud_routers_registered(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        routes = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/documents" in routes or "/api/documents/{document_id}" in routes
        assert "/api/chapters" in routes or "/api/chapters/{chapter_id}" in routes
        assert "/api/paragraphs" in routes or "/api/paragraphs/{paragraph_id}" in routes
        assert "/api/sentences" in routes or "/api/sentences/{sentence_id}" in routes

    def test_utterances_router_registered(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        routes = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/utterances/{utterance_id}" in routes

    def test_history_router_registered(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        routes = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/history/{chapter_id}" in routes

    def test_notifications_router_registered(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        routes = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/notifications" in routes

    def test_auth_routers_registered(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        routes = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/auth/login" in routes
        assert "/callback" in routes
        assert "/api/auth/me" in routes

    def test_app_state_router_registered(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        routes = {r.path for r in app.routes if hasattr(r, "path")}
        assert "/api/app/state" in routes

    def test_no_route_transfers_ownership(self) -> None:
        """Assignment is a command-line act, and this is what keeps it that way.

        An ownership transfer over HTTP would need its own authorization question — who
        may give away a manuscript — and there is no answer the editor should be trusted
        with. ``dockb users assign`` is the whole of that surface, so a route appearing
        here later is a decision that has been made by accident.
        """
        from dockb.app_factory import create_app

        paths = [r.path.lower() for r in create_app().routes if hasattr(r, "path")]
        assert not [path for path in paths if "assign" in path or "transfer" in path or "owner" in path]

    def test_all_http_methods_present(self) -> None:
        from dockb.app_factory import create_app

        app = create_app()
        method_path_pairs = {(r.path, frozenset(r.methods)) for r in app.routes if hasattr(r, "methods")}
        assert ("/api/documents", frozenset({"GET"})) in method_path_pairs
        assert ("/api/documents", frozenset({"POST"})) in method_path_pairs
        assert ("/api/documents/{document_id}", frozenset({"GET"})) in method_path_pairs
        assert ("/api/documents/{document_id}", frozenset({"PUT"})) in method_path_pairs
        assert ("/api/documents/{document_id}", frozenset({"DELETE"})) in method_path_pairs
        assert ("/api/notifications", frozenset({"GET"})) in method_path_pairs


# ---------------------------------------------------------------------------
# Composition — wire / unwire
# ---------------------------------------------------------------------------


class TestWireFunction:
    """wire() connects infrastructure to route-level DI globals."""

    def test_wire_exists(self) -> None:
        from dockb.composition import wire

        assert callable(wire)

    def test_unwire_exists(self) -> None:
        from dockb.composition import unwire

        assert callable(unwire)


class TestWireServices:  # pylint: disable=too-many-public-methods
    """wire() creates and injects real service instances into route modules."""

    def setup_method(self) -> None:
        from dockb.controllers.chapters import set_ch_service
        from dockb.controllers.documents import set_doc_service
        from dockb.controllers.history import set_history_service
        from dockb.controllers.notifications import set_session_context
        from dockb.controllers.paragraphs import set_para_service
        from dockb.controllers.sentences import set_sent_service

        set_doc_service(None)
        set_ch_service(None)
        set_para_service(None)
        set_sent_service(None)
        set_history_service(None)
        set_session_context(None)

    def teardown_method(self) -> None:
        from dockb.controllers.chapters import set_ch_service
        from dockb.controllers.documents import set_doc_service
        from dockb.controllers.history import set_history_service
        from dockb.controllers.notifications import set_session_context
        from dockb.controllers.paragraphs import set_para_service
        from dockb.controllers.sentences import set_sent_service

        set_doc_service(None)
        set_ch_service(None)
        set_para_service(None)
        set_sent_service(None)
        set_history_service(None)
        set_session_context(None)

    def test_wire_records_model_usage_in_the_account_store_until_unwired(self, tmp_path: Path) -> None:
        from dockb.composition import unwire, wire
        from dockb.infrastructure.accounts.model_usage import UsagePurpose
        from dockb.services.openai_usage import CallAttempt, UsageContext, record_usage

        def usage_rows() -> list[tuple[str]]:
            with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
                return connection.execute("SELECT account_id FROM model_usage").fetchall()

        context = UsageContext(account_id="acct-1", purpose=UsagePurpose.CHAT)
        body = {"usage": {"input_tokens": 1, "output_tokens": 1}}
        wire(MagicMock(), document_base_dir=tmp_path, accounts_base_dir=tmp_path)
        try:
            record_usage(context, "gpt-5.4", body, attempt=CallAttempt(timeout_seconds=120.0))
        finally:
            unwire()
        record_usage(context, "gpt-5.4", body, attempt=CallAttempt(timeout_seconds=120.0))

        assert usage_rows() == [("acct-1",)]

    def test_wire_deletes_the_sign_ins_that_ended_while_the_server_was_down(self, tmp_path: Path) -> None:
        from dockb.composition import unwire, wire
        from dockb.infrastructure.accounts.store import AccountStore

        store = AccountStore(base_dir=tmp_path, secret="any")
        store.create_user("abby", email=None, display_name="Abby")
        long_ago, far_ahead = "2020-01-01T00:00:00.000000+00:00", "2999-01-01T00:00:00.000000+00:00"
        store.add_session("abby", id_hash="ended", created_at=long_ago, expires_at=long_ago)
        store.add_session("abby", id_hash="live", created_at=far_ahead, expires_at=far_ahead)

        wire(MagicMock(), document_base_dir=tmp_path, accounts_base_dir=tmp_path)
        try:
            assert store.get_session("ended") is None
            assert store.get_session("live") is not None
        finally:
            unwire()

    def test_wire_reports_usage_from_the_account_store_until_unwired(self, tmp_path: Path) -> None:
        from dockb.composition import unwire, wire
        from dockb.controllers.admin import get_usage_report_service
        from dockb.infrastructure.accounts.store import AccountStore

        wire(MagicMock(), document_base_dir=tmp_path, accounts_base_dir=tmp_path)
        try:
            AccountStore(base_dir=tmp_path, secret="any").create_user("abby", email=None, display_name="Abby")
            assert [account.username for account in get_usage_report_service().accounts()] == ["abby"]
        finally:
            unwire()
        assert get_usage_report_service() is None

    def test_wire_marks_words_when_a_language_model_is_loaded(self, tmp_path: Path) -> None:
        from dockb.composition import unwire, wire
        from dockb.controllers.word_notes import get_word_notes_service

        wire(MagicMock(), document_base_dir=tmp_path, accounts_base_dir=tmp_path)
        try:
            (notes,) = get_word_notes_service().notes(["His approaching the door made her nervous."], "en-US")
            assert [note.kind for note in notes] == ["gerund"]
        finally:
            unwire()
        assert get_word_notes_service() is None

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_sets_all_services(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
    ) -> None:
        from dockb.composition import wire
        from dockb.controllers.chapters import get_ch_service
        from dockb.controllers.documents import get_doc_service
        from dockb.controllers.paragraphs import get_para_service
        from dockb.controllers.sentences import get_sent_service
        from dockb.controllers.utterances import get_utterance_repo

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf)

        assert get_doc_service() is not None
        assert get_ch_service() is not None
        assert get_ch_service()._mentions_repo is not None  # the save trigger evaluates mentions for real
        assert get_utterance_repo() is not None  # the speaker dialog's record route is wired
        assert get_para_service() is not None
        assert get_sent_service() is not None

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_puts_the_stored_model_work_back_on_the_list_and_keeps_new_work(  # pylint: disable=too-many-locals
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        from datetime import datetime, timezone

        from dockb.composition import unwire, wire
        from dockb.controllers.chapters import get_ch_service
        from dockb.infrastructure.accounts.pending_work import CHAPTER_ATTRIBUTION, PendingWork
        from dockb.infrastructure.accounts.store import AccountStore

        monkeypatch.setenv("DOCKB_SECRET_KEY", "test-secret")
        saved_at = datetime.now(timezone.utc)
        waiting = PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=saved_at)
        AccountStore(base_dir=tmp_path, secret="test-secret").put_pending_work(waiting)
        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf, accounts_base_dir=tmp_path)
        try:
            service = get_ch_service()
            scheduler = service._attribution_scheduler
            assert "c1" in scheduler._dirty
            service._schedule_attribution("c2", owner="acct-1")
            stored = {work.key for work in AccountStore(base_dir=tmp_path, secret="test-secret").list_pending_work()}
            assert stored == {"c1", "c2"}
        finally:
            unwire()

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_reads_each_accounts_after_hours_and_wakes_the_scheduler_when_they_change(  # pylint: disable=too-many-locals
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        from datetime import time
        from zoneinfo import ZoneInfo

        from dockb.composition import unwire, wire
        from dockb.controllers import app_state
        from dockb.controllers.chapters import get_ch_service
        from dockb.infrastructure.accounts.store import AccountStore

        monkeypatch.setenv("DOCKB_SECRET_KEY", "test-secret")
        store = AccountStore(base_dir=tmp_path, secret="test-secret")
        store.create_user("abby", email="abby@example.com", display_name="Abby")
        account_id = store.get_user("abby")["id"]
        store.set_app_state("abby", {"after_hours_start": "21:30", "time_zone": "Australia/Brisbane"})
        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf, accounts_base_dir=tmp_path)
        try:
            scheduler = get_ch_service()._attribution_scheduler
            after_hours = scheduler._after_hours_for(account_id)
            assert (after_hours.start, after_hours.time_zone) == (time(21, 30), ZoneInfo("Australia/Brisbane"))
            scheduler._woken = False
            app_state._after_hours_changed()
            assert scheduler._woken is True
        finally:
            unwire()

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_holds_attribution_until_the_mentions_work_ends(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
    ) -> None:
        from dockb.composition import unwire, wire
        from dockb.controllers.chapters import get_ch_service

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())
        wire(mock_sf)
        service = get_ch_service()
        release, attributed = threading.Event(), threading.Event()
        mentions_job = MagicMock()
        mentions_job.run.side_effect = lambda: release.wait(5)

        try:
            service._mentions_scheduler.schedule("c1", lambda: mentions_job)
            service._attribution_scheduler.run_now("c1", attributed.set)
            assert not attributed.wait(0.2)
            release.set()
            assert attributed.wait(5)
        finally:
            release.set()
            unwire()

    @patch("dockb.composition.MentionsRepository")
    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_gives_every_repository_the_pooled_session(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        mock_mentions_repo: MagicMock,
    ) -> None:
        from dockb.composition import wire
        from dockb.infrastructure.neo4j.pooled_session import PooledSession

        mock_sf = MagicMock()

        wire(mock_sf)

        pooled = mock_doc_repo.call_args[0][0]
        assert isinstance(pooled, PooledSession)
        for repository in (mock_sent_repo, mock_para_repo, mock_ch_repo, mock_mentions_repo):
            assert repository.call_args_list
            assert all(call[0][0] is pooled for call in repository.call_args_list)
        assert mock_uow_factory.call_args.kwargs["session"] is pooled
        mock_sf.session.assert_not_called()

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_sets_session_context(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
    ) -> None:
        from dockb.composition import wire
        from dockb.controllers.notifications import get_session_context

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf)

        ctx = get_session_context()
        assert ctx is not None

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_sets_history_service(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
    ) -> None:
        from dockb.composition import wire
        from dockb.controllers.history import get_history_service

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf, snapshot_base_dir=tmp_path)

        assert get_history_service() is not None

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_passes_document_store_to_doc_service(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        from dockb.composition import wire
        from dockb.controllers.documents import get_doc_service

        monkeypatch.setenv("DOCKB_SECRET_KEY", "test-secret")

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf, document_base_dir=tmp_path)

        svc = get_doc_service()
        # pylint: disable=protected-access
        assert svc._document_store_factory is not None
        assert svc._document_store_factory.for_account("acct-1").account_dir() == tmp_path / "acct-1"
        assert svc._document_locks is not None

    @patch("dockb.composition.DocumentService")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_drains_the_intent_journal(
        self,
        mock_uow_factory: MagicMock,
        mock_doc_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_sent_repo: MagicMock,
        mock_doc_service: MagicMock,
    ) -> None:
        from dockb.composition import wire

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf)

        mock_doc_service.return_value.recover.assert_called_once_with()

    def test_unwire_clears_services(self) -> None:
        from dockb.composition import unwire
        from dockb.controllers.chapters import get_ch_service
        from dockb.controllers.documents import get_doc_service
        from dockb.controllers.history import get_history_service
        from dockb.controllers.paragraphs import get_para_service
        from dockb.controllers.sentences import get_sent_service
        from dockb.controllers.utterances import get_utterance_repo

        unwire()

        assert get_doc_service() is None
        assert get_ch_service() is None
        assert get_para_service() is None
        assert get_sent_service() is None
        assert get_history_service() is None
        assert get_utterance_repo() is None

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_injects_auth_service_when_secret_present(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        from dockb.composition import unwire, wire
        from dockb.controllers.auth import get_auth_service
        from dockb.services.auth_service import AuthService

        monkeypatch.setenv("DOCKB_SECRET_KEY", "test-secret")
        monkeypatch.setenv("OAUTH_GITHUB_CLIENT_ID", "gh-id")
        monkeypatch.setenv("OAUTH_GITHUB_CLIENT_SECRET", "gh-secret")
        monkeypatch.setenv("DOCKB_SESSION_TTL_MINUTES", "120")

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf, document_base_dir=tmp_path)
        try:
            svc = get_auth_service()
            assert isinstance(svc, AuthService)
            assert svc.requires_login is True
            assert svc.providers == ["github"]
        finally:
            unwire()
        assert get_auth_service() is None

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_refuses_to_start_without_a_secret(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        """No ephemeral substitute: it would invalidate cookies, tokens and hashes on restart.

        ``load_dotenv`` is neutralized rather than the variable unset: ``wire`` loads a
        ``.env`` file itself, so deleting the variable would only let the developer's
        own file put it back.
        """
        from dockb.composition import wire

        monkeypatch.setattr("dockb.composition.load_dotenv", lambda *a, **k: None)
        monkeypatch.delenv("DOCKB_SECRET_KEY", raising=False)
        monkeypatch.delenv("OAUTH_GITHUB_CLIENT_ID", raising=False)
        monkeypatch.delenv("OAUTH_GITHUB_CLIENT_SECRET", raising=False)

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        with pytest.raises(ValueError, match="DOCKB_SECRET_KEY"):
            wire(mock_sf, document_base_dir=tmp_path)

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_refuses_to_start_on_a_blank_secret(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        """A whitespace secret would HMAC as an empty key, dropping the pepper silently."""
        from dockb.composition import wire

        monkeypatch.setenv("DOCKB_SECRET_KEY", "   ")

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        with pytest.raises(ValueError, match="DOCKB_SECRET_KEY"):
            wire(mock_sf, document_base_dir=tmp_path)

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_without_providers_still_requires_a_login(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        """No provider configured means password only, not no gate."""
        from dockb.composition import unwire, wire
        from dockb.controllers.auth import get_auth_service
        from dockb.services.auth_service import AuthService

        monkeypatch.setenv("DOCKB_SECRET_KEY", "test-secret")
        monkeypatch.delenv("OAUTH_GITHUB_CLIENT_ID", raising=False)
        monkeypatch.delenv("OAUTH_GITHUB_CLIENT_SECRET", raising=False)
        monkeypatch.delenv("OAUTH_GOOGLE_CLIENT_ID", raising=False)
        monkeypatch.delenv("OAUTH_GOOGLE_CLIENT_SECRET", raising=False)

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf, document_base_dir=tmp_path)
        try:
            svc = get_auth_service()
            assert isinstance(svc, AuthService)
            assert svc.requires_login is True
            assert svc.providers == []
        finally:
            unwire()
        assert get_auth_service() is None

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wired_me_without_a_cookie_is_401(  # pylint: disable=too-many-locals
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
        tmp_path,
        monkeypatch,
    ) -> None:
        """End to end through the real wiring, with providers present and the OS user set."""
        from fastapi.testclient import TestClient

        from dockb.app_factory import create_app
        from dockb.composition import unwire, wire

        monkeypatch.setenv("DOCKB_SECRET_KEY", "test-secret")
        monkeypatch.delenv("OAUTH_GITHUB_CLIENT_ID", raising=False)
        monkeypatch.delenv("OAUTH_GITHUB_CLIENT_SECRET", raising=False)
        monkeypatch.setenv("OAUTH_GOOGLE_CLIENT_ID", "google-id")
        monkeypatch.setenv("OAUTH_GOOGLE_CLIENT_SECRET", "google-secret")
        monkeypatch.setenv("USER", "dave")

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        wire(mock_sf, document_base_dir=tmp_path)
        try:
            client = TestClient(create_app())
            assert client.get("/api/auth/me").status_code == 401
            assert client.get("/api/app/state").status_code == 401
        finally:
            unwire()


class TestWireMcpIssuer:
    """wire() builds the shared MCP prompt-token issuer; unwire() clears it."""

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_wire_sets_a_live_shared_issuer(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
    ) -> None:
        from dockb.composition import get_mcp_issuer, unwire, wire

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        try:
            wire(mock_sf)
            issuer = get_mcp_issuer()
            token = issuer.mint("prompt-composition", "acct-1")
            assert issuer.verify(token) == "prompt-composition"
        finally:
            unwire()

    def test_get_mcp_issuer_raises_when_unwired(self) -> None:
        from dockb.composition import get_mcp_issuer, unwire

        unwire()
        with pytest.raises(RuntimeError):
            get_mcp_issuer()

    def test_unwire_clears_the_shared_issuer(self) -> None:
        from dockb.composition import get_mcp_issuer, set_mcp_issuer, unwire

        set_mcp_issuer(MagicMock())
        unwire()
        with pytest.raises(RuntimeError):
            get_mcp_issuer()

    @patch("dockb.composition.DocumentRepository")
    @patch("dockb.composition.ChapterRepository")
    @patch("dockb.composition.ParagraphRepository")
    @patch("dockb.composition.SentenceRepository")
    @patch("dockb.composition.UnitOfWorkFactory")
    def test_a_second_wire_returns_the_first_context(
        self,
        mock_uow_factory: MagicMock,
        mock_sent_repo: MagicMock,
        mock_para_repo: MagicMock,
        mock_ch_repo: MagicMock,
        mock_doc_repo: MagicMock,
    ) -> None:
        from dockb.composition import unwire, wire

        mock_sf = MagicMock()
        mock_sf.session.return_value.__enter__ = MagicMock(return_value=MagicMock())

        try:
            first = wire(mock_sf)
            second = wire(mock_sf)
            assert second is first
            assert mock_doc_repo.call_count == 1
        finally:
            unwire()


class TestResolveDocumentBaseDir:
    """resolve_document_base_dir provisions the server-owned markdown tree."""

    def test_defaults_to_cwd_dockb_chapters_dir(self, tmp_path, monkeypatch) -> None:

        from dockb.composition import resolve_document_base_dir

        monkeypatch.delenv("DOCKB_CHAPTERS_DIR", raising=False)
        monkeypatch.chdir(tmp_path)

        base = resolve_document_base_dir()

        expected = Path(tmp_path) / "dockb_chapters_dir"
        assert base == expected
        assert base.is_dir()

    def test_the_base_dir_is_not_a_git_repository(self, tmp_path, monkeypatch) -> None:
        """Each account directory is its own repository; the base holds only those.

        A repository here would put every account's documents in one history and let
        a title collision span accounts.
        """
        from dockb.composition import resolve_document_base_dir

        monkeypatch.setenv("DOCKB_CHAPTERS_DIR", str(tmp_path / "chapters"))

        base = resolve_document_base_dir()

        assert base.is_dir()
        assert not (base / ".git").exists()

    def test_uses_configured_dir_when_missing(self, tmp_path, monkeypatch) -> None:
        from dockb.composition import resolve_document_base_dir

        target = tmp_path / "chapters"
        monkeypatch.setenv("DOCKB_CHAPTERS_DIR", str(target))

        base = resolve_document_base_dir()

        assert base == target
        assert base.is_dir()

    def test_returns_existing_dir_without_clobbering(self, tmp_path, monkeypatch) -> None:

        from dockb.composition import resolve_document_base_dir

        existing = tmp_path / "chapters"
        existing.mkdir()
        marker = existing / "keep.txt"
        marker.write_text("hello", encoding="utf-8")

        base = resolve_document_base_dir(existing)

        assert base == existing
        assert marker.read_text(encoding="utf-8") == "hello"


# ---------------------------------------------------------------------------
# Request timing middleware
# ---------------------------------------------------------------------------


class TestTimingMiddleware:
    """TimingMiddleware logs a per-request total plus a stage breakdown."""

    def test_timing_middleware_registered_outermost(self) -> None:
        from dockb.app_factory import create_app
        from dockb.timing import TimingMiddleware

        app = create_app()
        middleware_classes = [m.cls for m in app.user_middleware]
        assert middleware_classes[0] is TimingMiddleware

    def test_request_logs_total_and_stage_breakdown(self, caplog) -> None:
        # The chapter-document route is a sync ``def``, so FastAPI runs it in a
        # threadpool: this exercises stage accumulation across that hop.
        import logging
        import re
        import time

        from dockb.controllers.chapters import set_ch_service
        from dockb.timing import measure

        class FakeChapterService:
            def open_document(self, chapter_id: str, owner: str = "", readonly: bool = False) -> str | None:
                with measure("fake.slow_stage"):
                    time.sleep(0.005)
                return "canonical text"

        set_ch_service(FakeChapterService())
        try:
            caplog.set_level(logging.INFO, logger="dockb.timing")
            with _as_a_signed_in_user() as client:
                response = client.get("/api/chapters/c1/document")
            assert response.status_code == 200
            lines = [r.message for r in caplog.records if r.name == "dockb.timing"]
            assert any(
                re.match(
                    r"^request GET /api/chapters/c1/document 200 \d+ms \| fake.slow_stage \d+ms$",
                    line,
                )
                for line in lines
            )
        finally:
            set_ch_service(None)

    def test_request_without_stages_logs_total_only(self, caplog) -> None:
        import logging
        import re

        from dockb.controllers.chapters import set_ch_service

        class QuietService:
            def open_document(self, chapter_id: str, owner: str = "", readonly: bool = False) -> str | None:
                return "text"

        set_ch_service(QuietService())
        try:
            caplog.set_level(logging.INFO, logger="dockb.timing")
            with _as_a_signed_in_user() as client:
                response = client.get("/api/chapters/c1/document")
            assert response.status_code == 200
            lines = [r.message for r in caplog.records if r.name == "dockb.timing"]
            assert any(re.match(r"^request GET /api/chapters/c1/document 200 \d+ms$", line) for line in lines)
        finally:
            set_ch_service(None)

    def test_raised_exception_logs_status_500(self, caplog) -> None:
        import logging
        import re

        from fastapi.testclient import TestClient

        from dockb.app_factory import create_app
        from dockb.controllers.auth import get_current_user, get_owner
        from dockb.controllers.chapters import set_ch_service

        class FailingService:
            def open_document(self, chapter_id: str, readonly: bool = False) -> str | None:
                raise RuntimeError("boom")

        set_ch_service(FailingService())
        try:
            caplog.set_level(logging.INFO, logger="dockb.timing")
            app = create_app()
            app.dependency_overrides[get_current_user] = lambda: "abby"
            app.dependency_overrides[get_owner] = lambda: "acct-1"
            client = TestClient(app, raise_server_exceptions=False)
            response = client.get("/api/chapters/c1/document")
            assert response.status_code == 500
            lines = [r.message for r in caplog.records if r.name == "dockb.timing"]
            assert any(re.match(r"^request GET /api/chapters/c1/document 500 \d+ms$", line) for line in lines)
        finally:
            set_ch_service(None)
