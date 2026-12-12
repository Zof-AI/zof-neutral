"""The room's repository comes from its Control Plane binding, never a server-wide default."""

import asyncio

import httpx
import pytest

from zof_neutral.db.db_models import workspace_scope
from zof_neutral.server import zof_room_binding
from zof_neutral.server.zof_room_binding import (
    Bound,
    ControlPlaneRoomRepositories,
    Unbound,
    Unknown,
    lookup_from_env,
    parse_binding,
    room_binding,
)

ROOM = "0d7f1a52-3c3e-4f0e-9a51-6f4f3f1d2a10"
BOUND = {"schema_version": 1, "room_id": ROOM, "company_id": "company-a", "repository": "a/b"}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    zof_room_binding.clear_cache()
    for name in (
        "ZOF_CONTROL_PLANE_URL",
        "ZOF_CONTROL_PLANE_TOKEN",
        "ZOF_DEV_ONLY_VERIFICATION_REPO",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (200, BOUND, Bound("a/b", "company-a")),
        (404, {"code": "room_not_bound"}, Unbound()),
        (404, {"code": "not_found"}, Unknown()),
        (404, None, Unknown()),
        (503, {"code": "unavailable"}, Unknown()),
        (500, BOUND, Unknown()),
        (200, {**BOUND, "room_id": "another-room"}, Unknown()),
        (200, {**BOUND, "schema_version": 2}, Unknown()),
        (200, {**BOUND, "repository": None}, Unknown()),
        (200, {**BOUND, "repository": "a/b/c"}, Unknown()),
        (200, {**BOUND, "company_id": "a:b"}, Unknown()),
        (200, [BOUND], Unknown()),
    ],
)
def test_parse_binding(status: int, payload: object, expected: object) -> None:
    assert parse_binding(status, payload, ROOM) == expected


async def test_control_plane_lookup_asks_for_the_room_in_its_workspace() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=BOUND)

    lookup = ControlPlaneRoomRepositories(
        "https://cp.example.test", "secret-token", transport=httpx.MockTransport(handle)
    )
    with workspace_scope(17):
        assert await room_binding(ROOM, lookup) == Bound("a/b", "company-a")
        assert await room_binding(ROOM, lookup) == Bound("a/b", "company-a")
    assert len(seen) == 1  # answered from the short cache the second time
    assert seen[0].url.path == (
        f"/internal/neutral/workspaces/17/rooms/{ROOM}/verification-repository"
    )
    assert seen[0].headers["Authorization"] == "Bearer secret-token"
    assert "secret-token" not in repr(lookup)


@pytest.mark.parametrize(
    "fail",
    [
        lambda request: httpx.Response(503),
        lambda request: httpx.Response(200, content=b"not json"),
        lambda request: httpx.Response(200, content=b"x" * 20_000),
        lambda request: httpx.Response(302, headers={"Location": "https://elsewhere.test"}),
    ],
    ids=["unavailable", "not-json", "too-large", "redirect"],
)
async def test_a_failed_lookup_is_unknown_and_not_cached(fail) -> None:
    def raise_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    for handle in (fail, raise_error):
        calls = 0

        def counted(request: httpx.Request, handle=handle) -> httpx.Response:
            nonlocal calls
            calls += 1
            return handle(request)

        lookup = ControlPlaneRoomRepositories(
            "https://cp.example.test", "t", transport=httpx.MockTransport(counted)
        )
        assert await room_binding(ROOM, lookup) == Unknown()
        assert await room_binding(ROOM, lookup) == Unknown()
        assert calls == 2


def await_binding(lookup: zof_room_binding.RoomRepositoryLookup) -> object:
    return asyncio.run(lookup.lookup(0, ROOM))


def test_dev_only_repository_is_ignored_once_a_control_plane_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOF_DEV_ONLY_VERIFICATION_REPO", "dev/only")
    assert await_binding(lookup_from_env()) == Bound("dev/only", None)
    monkeypatch.setenv("ZOF_CONTROL_PLANE_URL", "https://cp.example.test")
    monkeypatch.setenv("ZOF_CONTROL_PLANE_TOKEN", "t")
    assert isinstance(lookup_from_env(), ControlPlaneRoomRepositories)
    monkeypatch.delenv("ZOF_CONTROL_PLANE_TOKEN")
    assert await_binding(lookup_from_env()) == Unknown()


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, Unbound()),
        ({"ZOF_DEV_ONLY_VERIFICATION_REPO": "dev/only"}, Bound("dev/only", None)),
        ({"ZOF_CONTROL_PLANE_URL": "https://cp.example.test"}, Unknown()),
        (
            {"ZOF_CONTROL_PLANE_URL": "http://cp.example.test", "ZOF_CONTROL_PLANE_TOKEN": "t"},
            Unknown(),
        ),
    ],
    ids=["nothing-connected", "dev-only", "missing-token", "plain-http"],
)
async def test_server_configuration(
    env: dict[str, str], expected: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert await room_binding(ROOM) == expected


async def test_dev_only_repository_never_serves_another_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOF_DEV_ONLY_VERIFICATION_REPO", "dev/only")
    assert await room_binding(ROOM) == Bound("dev/only", None)
    with workspace_scope(17):
        assert await room_binding(ROOM) == Unbound()
