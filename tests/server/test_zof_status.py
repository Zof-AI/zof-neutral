"""The home Tests section reads whether this workspace is connected to a Zof company."""

import logging

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from zof_neutral.db.db_models import workspace_scope
from zof_neutral.server import zof_status
from zof_neutral.server.routes.zof_status import create_zof_status_router
from zof_neutral.server.zof_repository_binding import ControlPlaneRepositories
from zof_neutral.server.zof_status import ZofStatus, workspace_status

TOKEN = "secret-token-value"
CONNECTED = {
    "schema_version": 1,
    "workspace_id": "17",
    "company_id": "company-a",
    "company_name": "Example Co",
    "connected_at": "2026-12-01T00:00:00Z",
}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    zof_status.clear_cache()
    for name in ("ZOF_CONTROL_PLANE_URL", "ZOF_CONTROL_PLANE_TOKEN", "ZOF_CONSOLE_ORIGIN"):
        monkeypatch.delenv(name, raising=False)


def _lookup(handle) -> ControlPlaneRepositories:
    return ControlPlaneRepositories(
        "https://cp.example.test", TOKEN, transport=httpx.MockTransport(handle)
    )


def _answer(status: int, payload: object = None):
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    return _lookup(handle)


async def test_connected_names_the_company_and_reads_this_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOF_CONSOLE_ORIGIN", "https://console.example.test/")
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=CONNECTED)

    with workspace_scope(17):
        status = await workspace_status(_lookup(handle))
    assert status == ZofStatus(
        connected=True,
        company_name="Example Co",
        console_origin="https://console.example.test",
    )
    assert seen[0].url.path == "/internal/neutral/workspaces/17"
    assert seen[0].headers["Authorization"] == f"Bearer {TOKEN}"


async def test_not_bound_is_not_connected() -> None:
    with workspace_scope(17):
        status = await workspace_status(
            _answer(404, {"code": "workspace_not_bound", "detail": "x"})
        )
    assert status == ZofStatus(connected=False, reason="workspace_not_bound")


@pytest.mark.parametrize(
    ("status", "payload", "reason"),
    [
        (401, {"code": "unauthorized"}, "unauthorized"),
        (403, {"code": "forbidden"}, "forbidden"),
        (429, {"code": "rate_limited"}, "rate_limited"),
        (503, {"code": "unavailable"}, "unavailable"),
        (500, CONNECTED, "unexpected_status"),
        (404, {"code": "other"}, "unexpected_status"),
        (200, None, "invalid_answer"),
        (200, {**CONNECTED, "workspace_id": "18"}, "invalid_answer"),
        (200, {**CONNECTED, "company_name": 7}, "invalid_answer"),
    ],
)
async def test_every_other_answer_is_not_connected_with_a_reason(
    status: int, payload: object, reason: str
) -> None:
    with workspace_scope(17):
        answer = await workspace_status(_answer(status, payload))
    assert answer == ZofStatus(connected=False, reason=reason)


async def test_timeout_and_unreachable_are_not_connected() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with workspace_scope(17):
        assert (await workspace_status(_lookup(timeout))).reason == "timeout"
        zof_status.clear_cache()
        assert (await workspace_status(_lookup(refused))).reason == "unreachable"


async def test_unconfigured_is_not_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    assert await workspace_status() == ZofStatus(connected=False, reason="not_configured")
    monkeypatch.setenv("ZOF_CONTROL_PLANE_URL", "https://cp.example.test")
    zof_status.clear_cache()
    assert await workspace_status() == ZofStatus(connected=False, reason="not_configured")


async def test_an_invalid_console_origin_shows_no_links(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOF_CONSOLE_ORIGIN", "http://console.example.test")
    with workspace_scope(17):
        status = await workspace_status(_answer(200, CONNECTED))
    assert status.connected is True
    assert status.console_origin is None


async def test_answers_are_cached_per_workspace_for_30_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(zof_status.time, "monotonic", lambda: clock[0])
    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={**CONNECTED, "workspace_id": request.url.path[-2:]})

    lookup = _lookup(handle)
    with workspace_scope(17):
        await workspace_status(lookup)
        await workspace_status(lookup)
    with workspace_scope(18):
        await workspace_status(lookup)
    assert len(calls) == 2
    clock[0] += 31
    with workspace_scope(17):
        await workspace_status(lookup)
    assert len(calls) == 3


def test_route_returns_the_status_and_never_the_credential(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("ZOF_CONTROL_PLANE_URL", "https://cp.example.test")
    monkeypatch.setenv("ZOF_CONTROL_PLANE_TOKEN", TOKEN)

    async def fake(lookup=None) -> ZofStatus:
        return ZofStatus(connected=False, reason="unauthorized")

    monkeypatch.setattr("zof_neutral.server.routes.zof_status.workspace_status", fake)
    app = FastAPI()
    app.include_router(create_zof_status_router(None))
    caplog.set_level(logging.DEBUG)
    response = TestClient(app).get("/v1/zof/status")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "connected": False,
        "company_name": None,
        "console_origin": None,
        "reason": "unauthorized",
    }
    assert TOKEN not in response.text
    assert TOKEN not in caplog.text


async def test_credential_never_reaches_logs_or_the_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    lookup = _answer(401, {"code": "unauthorized", "detail": f"bad {TOKEN}"})
    with workspace_scope(17):
        status = await workspace_status(lookup)
    assert TOKEN not in status.model_dump_json()
    assert TOKEN not in repr(lookup)
    assert TOKEN not in caplog.text


def test_route_requires_a_signed_in_user() -> None:
    class NoUser:
        def get_user_id(self, request) -> None:
            return None

    app = FastAPI()
    app.include_router(create_zof_status_router(NoUser()))  # type: ignore[arg-type]
    response = TestClient(app, raise_server_exceptions=False).get("/v1/zof/status")
    assert response.status_code != 200
