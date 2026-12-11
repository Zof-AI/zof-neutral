"""A commit's repository is checked only when the workspace's company connected it."""

import asyncio

import httpx
import pytest

from omnigent.db.db_models import workspace_scope
from omnigent.server import zof_repository_binding
from omnigent.server.zof_repository_binding import (
    BUSY,
    UNAVAILABLE,
    WORKSPACE_NOT_BOUND,
    Connected,
    ControlPlaneRepositories,
    FixedRepositories,
    Problem,
    lookup_from_env,
    parse_answer,
    repository_binding,
    session_repository,
)

REPO = "Acme/Checkout"
CONNECTED = {
    "schema_version": 1,
    "workspace_id": "17",
    "company_id": "company-a",
    "repository": "acme/checkout",
}
NOT_BOUND = Problem("workspace_not_bound", WORKSPACE_NOT_BOUND)
NOT_CONNECTED = Problem(
    "repository_not_connected", "Acme/Checkout isn't connected to Zof for this workspace."
)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    zof_repository_binding.clear_cache()
    for name in (
        "ZOF_CONTROL_PLANE_URL",
        "ZOF_CONTROL_PLANE_TOKEN",
        "ZOF_DEV_ONLY_VERIFICATION_REPO",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("status", "payload", "expected"),
    [
        (200, CONNECTED, Connected("acme/checkout", "company-a")),
        (404, {"code": "workspace_not_bound"}, NOT_BOUND),
        (404, {"code": "repository_not_connected"}, NOT_CONNECTED),
        (
            422,
            {"code": "invalid_request"},
            Problem(
                "invalid_request",
                "Zof can't check Acme/Checkout: it isn't a repository name Zof accepts.",
            ),
        ),
        (429, {"code": "rate_limited"}, Problem("rate_limited", BUSY)),
        (503, {"code": "unavailable"}, UNAVAILABLE),
        (403, {"code": "forbidden"}, UNAVAILABLE),
        (404, {"code": "room_not_bound"}, UNAVAILABLE),
        (404, {"code": "not_found"}, UNAVAILABLE),
        (404, None, UNAVAILABLE),
        (422, {"code": "other"}, UNAVAILABLE),
        (500, CONNECTED, UNAVAILABLE),
        (200, {**CONNECTED, "workspace_id": "18"}, UNAVAILABLE),
        (200, {**CONNECTED, "workspace_id": 17}, UNAVAILABLE),
        (200, {**CONNECTED, "schema_version": 2}, UNAVAILABLE),
        (200, {**CONNECTED, "repository": "acme/other"}, UNAVAILABLE),
        (200, {**CONNECTED, "repository": None}, UNAVAILABLE),
        (200, {**CONNECTED, "repository": "a/b/c"}, UNAVAILABLE),
        (200, {**CONNECTED, "company_id": "a:b"}, UNAVAILABLE),
        (200, [CONNECTED], UNAVAILABLE),
    ],
)
def test_parse_answer(status: int, payload: object, expected: object) -> None:
    assert parse_answer(status, payload, 17, REPO) == expected


def test_only_control_plane_refusals_count_as_refused() -> None:
    assert NOT_BOUND.refused and NOT_CONNECTED.refused
    assert not UNAVAILABLE.refused and not Problem("rate_limited", BUSY).refused


async def test_lookup_asks_for_the_commits_repository_in_its_workspace() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=CONNECTED)

    lookup = ControlPlaneRepositories(
        "https://cp.example.test", "secret-token", transport=httpx.MockTransport(handle)
    )
    with workspace_scope(17):
        assert await repository_binding(REPO, lookup) == Connected("acme/checkout", "company-a")
        # The cache key is (workspace, repository), whatever the link's letter case.
        assert await repository_binding("acme/checkout", lookup) == Connected(
            "acme/checkout", "company-a"
        )
        assert len(seen) == 1
        # A fresh read before a receipt always asks again.
        await repository_binding(REPO, lookup, fresh=True)
        assert len(seen) == 2
    assert seen[0].url.path == "/internal/neutral/workspaces/17/repositories/Acme/Checkout"
    assert seen[0].headers["Authorization"] == "Bearer secret-token"
    assert "secret-token" not in repr(lookup)


async def test_cache_is_per_workspace_and_per_repository() -> None:
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        workspace = request.url.path.split("/")[4]
        if workspace == "17" and request.url.path.endswith("/acme/checkout"):
            return httpx.Response(200, json=CONNECTED)
        if workspace == "17":
            return httpx.Response(404, json={"code": "repository_not_connected"})
        return httpx.Response(404, json={"code": "workspace_not_bound"})

    lookup = ControlPlaneRepositories(
        "https://cp.example.test", "t", transport=httpx.MockTransport(handle)
    )
    for _ in range(2):
        with workspace_scope(17):
            assert isinstance(await repository_binding("acme/checkout", lookup), Connected)
            other = await repository_binding("acme/other", lookup)
            assert isinstance(other, Problem) and other.code == "repository_not_connected"
        with workspace_scope(18):
            assert await repository_binding("acme/checkout", lookup) == NOT_BOUND
    assert len(seen) == 3


@pytest.mark.parametrize(
    "fail",
    [
        lambda request: httpx.Response(503, json={"code": "unavailable"}),
        lambda request: httpx.Response(429, json={"code": "rate_limited"}),
        lambda request: httpx.Response(200, content=b"not json"),
        lambda request: httpx.Response(200, content=b"x" * 20_000),
        lambda request: httpx.Response(302, headers={"Location": "https://elsewhere.test"}),
    ],
    ids=["unavailable", "rate-limited", "not-json", "too-large", "redirect"],
)
async def test_a_failed_lookup_fails_closed_and_is_not_cached(fail) -> None:
    def raise_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    for handle in (fail, raise_error):
        calls = 0

        def counted(request: httpx.Request, handle=handle) -> httpx.Response:
            nonlocal calls
            calls += 1
            return handle(request)

        lookup = ControlPlaneRepositories(
            "https://cp.example.test", "t", transport=httpx.MockTransport(counted)
        )
        for _ in range(2):
            answer = await repository_binding(REPO, lookup)
            assert isinstance(answer, Problem) and not answer.refused
        assert calls == 2


async def test_a_name_that_is_not_owner_and_name_is_never_sent() -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise AssertionError("sent")

    lookup = ControlPlaneRepositories(
        "https://cp.example.test", "t", transport=httpx.MockTransport(unreachable)
    )
    answer = await lookup.lookup(17, "a/b/../c")
    assert isinstance(answer, Problem) and answer.code == "invalid_request"


def await_answer(lookup: zof_repository_binding.RepositoryLookup, repo: str) -> object:
    return asyncio.run(lookup.lookup(0, repo))


def test_dev_only_repository_is_ignored_once_a_control_plane_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOF_DEV_ONLY_VERIFICATION_REPO", "dev/only")
    assert await_answer(lookup_from_env(), "Dev/Only") == Connected("dev/only", None)
    monkeypatch.setenv("ZOF_CONTROL_PLANE_URL", "https://cp.example.test")
    monkeypatch.setenv("ZOF_CONTROL_PLANE_TOKEN", "t")
    assert isinstance(lookup_from_env(), ControlPlaneRepositories)
    monkeypatch.delenv("ZOF_CONTROL_PLANE_TOKEN")
    assert await_answer(lookup_from_env(), "dev/only") == UNAVAILABLE


@pytest.mark.parametrize(
    ("env", "repo", "expected"),
    [
        ({}, "dev/only", NOT_BOUND),
        ({"ZOF_DEV_ONLY_VERIFICATION_REPO": "dev/only"}, "dev/only", Connected("dev/only", None)),
        (
            {"ZOF_DEV_ONLY_VERIFICATION_REPO": "dev/only"},
            "dev/other",
            Problem(
                "repository_not_connected", "dev/other isn't connected to Zof for this workspace."
            ),
        ),
        ({"ZOF_CONTROL_PLANE_URL": "https://cp.example.test"}, "dev/only", UNAVAILABLE),
        (
            {"ZOF_CONTROL_PLANE_URL": "http://cp.example.test", "ZOF_CONTROL_PLANE_TOKEN": "t"},
            "dev/only",
            UNAVAILABLE,
        ),
    ],
    ids=["nothing-connected", "dev-only", "dev-only-other-repo", "missing-token", "plain-http"],
)
async def test_server_configuration(
    env: dict[str, str], repo: str, expected: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert await repository_binding(repo) == expected


async def test_dev_only_repository_never_serves_another_workspace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOF_DEV_ONLY_VERIFICATION_REPO", "dev/only")
    assert await repository_binding("dev/only") == Connected("dev/only", None)
    lookup = lookup_from_env()
    assert isinstance(lookup, FixedRepositories) and lookup.workspace_problem(0) is None
    with workspace_scope(17):
        assert await repository_binding("dev/only") == NOT_BOUND
    assert lookup.workspace_problem(17) == NOT_BOUND


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        ({}, None),
        ({"omnigent.sandbox.repo.0": "https://github.com/Acme/Checkout"}, "acme/checkout"),
        (
            {"omnigent.sandbox.repo.0": "https://github.com/acme/checkout.git#main"},
            "acme/checkout",
        ),
        ({"omnigent.sandbox.repo.0": "git@github.com:acme/checkout.git"}, "acme/checkout"),
        ({"omnigent.sandbox.repo": "https://github.com/acme/checkout"}, "acme/checkout"),
        (
            {
                "omnigent.sandbox.repo.0": "https://github.com/acme/checkout",
                "omnigent.sandbox.repo.1": "https://github.com/acme/ledger",
            },
            None,
        ),
        (
            {
                "omnigent.sandbox.repo.0": "https://github.com/acme/checkout",
                "omnigent.sandbox.repo.1": "https://gitlab.com/acme/ledger",
            },
            "acme/checkout",
        ),
        ({"omnigent.sandbox.repo.0": "https://gitlab.com/acme/checkout"}, None),
    ],
    ids=["none", "https", "branch", "ssh", "legacy", "two-repos", "one-github", "gitlab"],
)
def test_session_repository_is_the_one_github_workspace_repo(
    labels: dict[str, str], expected: str | None
) -> None:
    assert session_repository(labels) == expected
