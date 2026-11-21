"""Tests for scheduling delayed chapter attribution from the editor."""

from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.controllers.auth import get_current_user, get_owner
from dockb.controllers.chapters import schedule_attribution, set_ch_service


def _client(service: MagicMock) -> TestClient:
    app = FastAPI()
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    app.dependency_overrides[get_current_user] = lambda: "abby"
    app.add_api_route(
        "/api/chapters/{chapter_id}/attribution/schedule",
        schedule_attribution,
        methods=["POST"],
    )
    set_ch_service(service)
    return TestClient(app)


def teardown_function() -> None:
    set_ch_service(None)


def test_the_route_schedules_attribution_for_the_signed_in_owner() -> None:
    service = MagicMock()
    service.schedule_attribution.return_value = True
    client = _client(service)

    response = client.post("/api/chapters/c1/attribution/schedule")

    assert response.status_code == 200
    assert response.json() == {"status": {"code": "ok", "message": "success"}}
    service.schedule_attribution.assert_called_once_with("c1", owner="acct-1")


def test_a_chapter_the_owner_cannot_reach_answers_not_found() -> None:
    service = MagicMock()
    service.schedule_attribution.return_value = False
    client = _client(service)

    response = client.post("/api/chapters/c1/attribution/schedule")

    assert response.status_code == 404
    assert response.json() == {"detail": "chapter_not_found: c1"}
