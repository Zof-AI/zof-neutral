"""Whether Zof may check a commit's repository for this workspace, read from the Control Plane.

The Control Plane owns which company a Neutral workspace is connected to and which
repositories that company connected. Neutral only asks, once per posted commit, with
the commit link's own ``owner/name``. A refusal or a failed lookup is never answered
with some other repository.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Final, Literal, Protocol
from urllib.parse import quote

import httpx

from omnigent.db.db_models import DEFAULT_WORKSPACE_ID, current_workspace_id
from omnigent.entities import Conversation
from omnigent.server.zof_verification import REPOSITORY
from omnigent.zof.copilot_client import _untraced_send

WORKSPACE_NOT_BOUND: Final = (
    "This workspace isn't connected to Zof yet. "
    "A workspace admin can connect it in the Zof Console."
)
CANT_CHECK_NOW: Final = "Zof can't check right now. Try again in a minute."
BUSY: Final = "Zof is busy checking other commits. Try again in a minute."


def repository_not_connected(repo: str) -> str:
    return f"{repo} isn't connected to Zof for this workspace."


def invalid_repository(repo: str) -> str:
    return f"Zof can't check {repo}: it isn't a repository name Zof accepts."


# Local development only. Read only while no Control Plane lookup is configured, so a
# real binding always wins and production never consults it.
DEV_ONLY_REPO_ENV: Final = "ZOF_DEV_ONLY_VERIFICATION_REPO"
CONTROL_PLANE_URL_ENV: Final = "ZOF_CONTROL_PLANE_URL"
CONTROL_PLANE_TOKEN_ENV: Final = "ZOF_CONTROL_PLANE_TOKEN"

_COMPANY: Final = re.compile(r"[A-Za-z0-9_-]{1,64}")  # the Control Plane's company id rule
_MAX_BODY: Final = 16_384
_CACHE_SECONDS: Final = 30.0
_CACHE_LIMIT: Final = 4_096

type ProblemCode = Literal[
    "workspace_not_bound",
    "repository_not_connected",
    "invalid_request",
    "rate_limited",
    "unavailable",
]
type Refusal = Literal["workspace_not_bound", "repository_not_connected", "invalid_request"]


@dataclass(frozen=True)
class Connected:
    """The commit's repository is one the workspace's company connected."""

    repo: str
    company_id: str | None


@dataclass(frozen=True)
class Problem:
    """Why Zof can't check this repository. Every problem fails closed."""

    code: ProblemCode
    message: str

    @property
    def refused(self) -> bool:
        """The Control Plane said no, as opposed to not answering."""
        return self.code in ("workspace_not_bound", "repository_not_connected", "invalid_request")


type RepositoryAnswer = Connected | Problem

UNAVAILABLE: Final = Problem("unavailable", CANT_CHECK_NOW)


def _refusal(code: Refusal, repo: str) -> Problem:
    if code == "workspace_not_bound":
        return Problem(code, WORKSPACE_NOT_BOUND)
    if code == "repository_not_connected":
        return Problem(code, repository_not_connected(repo))
    return Problem(code, invalid_repository(repo))


class RepositoryLookup(Protocol):
    async def lookup(self, workspace_id: int, repo: str) -> RepositoryAnswer: ...


def parse_answer(status: int, payload: object, workspace_id: int, repo: str) -> RepositoryAnswer:
    """The Control Plane's answer, checked at the boundary. Anything unexpected is unavailable."""
    code = payload.get("code") if isinstance(payload, dict) else None
    if status == 404 and code == "workspace_not_bound":
        return _refusal("workspace_not_bound", repo)
    if status == 404 and code == "repository_not_connected":
        return _refusal("repository_not_connected", repo)
    if status == 422 and code == "invalid_request":
        return _refusal("invalid_request", repo)
    if status == 429:
        return Problem("rate_limited", BUSY)
    if status != 200 or not isinstance(payload, dict):
        return UNAVAILABLE
    answered, company = payload.get("repository"), payload.get("company_id")
    if (
        payload.get("schema_version") != 1
        or payload.get("workspace_id") != str(workspace_id)
        or not isinstance(answered, str)
        or not REPOSITORY.fullmatch(answered)
        or answered.lower() != repo.lower()
        or not isinstance(company, str)
        or not _COMPANY.fullmatch(company)
    ):
        return UNAVAILABLE
    return Connected(answered.lower(), company)


def _valid_origin(value: str) -> bool:
    try:
        url = httpx.URL(value)
    except (httpx.InvalidURL, ValueError):
        return False
    return bool(
        url.host
        and not url.userinfo
        and url.path in ("", "/")
        and not url.query
        and not url.fragment
        and (url.scheme == "https" or (url.scheme == "http" and url.host in {"127.0.0.1", "::1"}))
    )


class ControlPlaneRepositories:
    """`GET /internal/neutral/workspaces/{workspace}/repositories/{owner}/{name}`."""

    def __init__(
        self, origin: str, token: str, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.origin = origin.rstrip("/")
        self._token = token
        self.transport = transport

    def __repr__(self) -> str:
        return f"ControlPlaneRepositories({self.origin!r})"

    async def lookup(self, workspace_id: int, repo: str) -> RepositoryAnswer:
        if not REPOSITORY.fullmatch(repo):
            return _refusal("invalid_request", repo)
        owner, name = repo.split("/")
        path = (
            f"/internal/neutral/workspaces/{workspace_id}/repositories/"
            f"{quote(owner, safe='')}/{quote(name, safe='')}"
        )
        try:
            with _untraced_send():
                async with (
                    httpx.AsyncClient(
                        transport=self.transport,
                        trust_env=False,
                        follow_redirects=False,
                        timeout=2.0,
                    ) as client,
                    client.stream(
                        "GET",
                        self.origin + path,
                        headers={
                            "Accept": "application/json",
                            "Accept-Encoding": "identity",
                            "Authorization": f"Bearer {self._token}",
                        },
                    ) as response,
                ):
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > _MAX_BODY:
                            return UNAVAILABLE
                    status = response.status_code
            payload = json.loads(body) if body else None
        except (httpx.HTTPError, ValueError, UnicodeError):
            return UNAVAILABLE
        return parse_answer(status, payload, workspace_id, repo)


class FixedRepositories:
    """Local setups without a Control Plane: one dev-only repository, or why none is checked."""

    def __init__(self, repo: str | None, problem: Problem | None = None) -> None:
        self.repo = repo
        self.problem = problem

    def workspace_problem(self, workspace_id: int) -> Problem | None:
        """Why no commit can be checked in this workspace, known without asking anyone."""
        if self.problem is not None:
            return self.problem
        # One repository for every room is a single-company local setup, never multi-tenant.
        if self.repo is None or workspace_id != DEFAULT_WORKSPACE_ID:
            return Problem("workspace_not_bound", WORKSPACE_NOT_BOUND)
        return None

    async def lookup(self, workspace_id: int, repo: str) -> RepositoryAnswer:
        if (problem := self.workspace_problem(workspace_id)) is not None:
            return problem
        assert self.repo is not None
        if repo.lower() != self.repo.lower():
            return _refusal("repository_not_connected", repo)
        return Connected(self.repo.lower(), None)


def lookup_from_env() -> RepositoryLookup:
    """Read at the point of use so a configuration change applies without a restart."""
    origin = os.environ.get(CONTROL_PLANE_URL_ENV, "").strip()
    if origin:
        token = os.environ.get(CONTROL_PLANE_TOKEN_ENV, "").strip()
        if not _valid_origin(origin) or not token:
            return FixedRepositories(None, UNAVAILABLE)
        return ControlPlaneRepositories(origin, token)
    dev_repo = os.environ.get(DEV_ONLY_REPO_ENV, "").strip()
    return FixedRepositories(dev_repo if REPOSITORY.fullmatch(dev_repo) else None)


_MAX_SIDE_CHAT_DEPTH: Final = 8


def room_of(
    conversation: Conversation, get_conversation: Callable[[str], Conversation | None]
) -> Conversation | None:
    """A sub-agent belongs to the root of its tree, and a side chat to the room it forked from.

    Blocking: reads the store. ``None`` when a side chat's room is gone or too deep.
    """
    for _ in range(_MAX_SIDE_CHAT_DEPTH):
        root_id = conversation.root_conversation_id or conversation.id
        if root_id != conversation.id:
            root = get_conversation(root_id)
            if root is None:
                return None
            conversation = root
        if conversation.side_chat_parent_id is None:
            return conversation
        parent = get_conversation(conversation.side_chat_parent_id)
        if parent is None:
            return None
        conversation = parent
    return None


def session_repository(labels: Mapping[str, str]) -> str | None:
    """The one GitHub ``owner/name`` a managed session's workspace was cloned from.

    ``None`` when the session has no repository workspace, or more than one: the caller
    then asks the person which repository they mean instead of guessing.
    """
    from omnigent.host.workspace_git.context import sanitize_remote_url
    from omnigent.server.managed_hosts import read_managed_repo_workspaces

    found: set[str] = set()
    for workspace in read_managed_repo_workspaces(labels):
        identity = sanitize_remote_url(workspace.partition("#")[0])
        if identity is not None and identity.host == "github.com":
            repo = f"{identity.owner}/{identity.repo}"
            if REPOSITORY.fullmatch(repo):
                found.add(repo.lower())
    return found.pop() if len(found) == 1 else None


# custom-lint: disable-next=workspace-scoped-cache -- the key holds the workspace id
_cache: dict[tuple[str, int, str], tuple[float, RepositoryAnswer]] = {}


def clear_cache() -> None:
    _cache.clear()


async def repository_binding(
    repo: str, lookup: RepositoryLookup | None = None, *, fresh: bool = False
) -> RepositoryAnswer:
    """Whether the current workspace may check *repo*. Only Control Plane answers are cached."""
    lookup = lookup if lookup is not None else lookup_from_env()
    workspace_id = current_workspace_id()
    if not isinstance(lookup, ControlPlaneRepositories):
        return await lookup.lookup(workspace_id, repo)
    key = (lookup.origin, workspace_id, repo.lower())
    now = time.monotonic()
    cached = _cache.get(key)
    if cached is not None and cached[0] > now and not fresh:
        return cached[1]
    answer = await lookup.lookup(workspace_id, repo)
    _cache.pop(key, None)
    if isinstance(answer, Connected) or answer.refused:
        if len(_cache) >= _CACHE_LIMIT:
            _cache.clear()
        _cache[key] = (now + _CACHE_SECONDS, answer)
    return answer
