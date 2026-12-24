"""A burst of password checks must leave the threads that serve every other route free."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator

import httpx
import pytest

from dockb.app_factory import create_app
from dockb.controllers.auth import set_auth_service
from dockb.services.auth_service import LoginFailedError

# More than the 40 threads the server shares between its ordinary routes.
_BURST = 60


class _BusyAuthService:
    """Answers ordinary questions at once, and holds every password check until released."""

    requires_login = True
    providers: list[str] = []

    def __init__(self) -> None:
        self.release = threading.Event()

    def resolve_cookie(self, _token: str) -> str:
        return "abby"

    def _hold(self) -> None:
        self.release.wait(timeout=20)
        raise LoginFailedError("invalid username or password")

    def login_with_password(self, _username: str, _password: str, *, client_ip: str) -> None:
        assert client_ip
        self._hold()

    def change_password(self, _username: str, _current: str, _new: str) -> None:
        self._hold()

    def reset_password(self, _token: str, _new: str, *, client_ip: str) -> None:
        assert client_ip
        self._hold()


@pytest.fixture(name="service")
def fixture_service() -> Iterator[_BusyAuthService]:
    service = _BusyAuthService()
    set_auth_service(service)
    yield service
    service.release.set()
    set_auth_service(None)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/auth/login/password", {"username": "abby", "password": "guess"}),
        ("/api/auth/change-password", {"current_password": "guess", "new_password": "another guess"}),
        ("/api/auth/password-reset/confirm", {"token": "guess", "new_password": "another guess"}),
    ],
)
def test_other_routes_answer_during_a_burst_of_password_checks(service, path: str, body: dict[str, str]) -> None:
    async def burst_then_ask() -> int:
        transport = httpx.ASGITransport(app=create_app(), raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="https://testserver") as client:
            checks = [asyncio.create_task(client.post(path, json=body)) for _ in range(_BURST)]
            await asyncio.sleep(0.3)
            try:
                answer = await asyncio.wait_for(client.get("/api/auth/config"), timeout=3)
            finally:
                service.release.set()
                await asyncio.gather(*checks)
        return answer.status_code

    assert asyncio.run(burst_then_ask()) == 200
