"""Which repository Zof verifies for a room, read from the Control Plane's room bindings.

The Control Plane owns which company a room belongs to and which repository that
company connected. Neutral only asks. A room with no binding, or a lookup that
fails, is never checked against some other repository.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Protocol
from urllib.parse import quote

import httpx

from zof_neutral.db.db_models import DEFAULT_WORKSPACE_ID, current_workspace_id
from zof_neutral.entities import Conversation
from zof_neutral.server.zof_verification import REPOSITORY
from zof_neutral.zof.copilot_client import _untraced_send

NO_REPOSITORY: Final = "Zof can't check this room yet: no repository connected."
LOOKUP_FAILED: Final = (
    "Zof can't check this room right now: its connected repository couldn't be read. "
    "Try again shortly."
)

# Local development only. Read only while no Control Plane lookup is configured, so a
# real binding always wins and production never consults it.
DEV_ONLY_REPO_ENV: Final = "ZOF_DEV_ONLY_VERIFICATION_REPO"
CONTROL_PLANE_URL_ENV: Final = "ZOF_CONTROL_PLANE_URL"
CONTROL_PLANE_TOKEN_ENV: Final = "ZOF_CONTROL_PLANE_TOKEN"

_COMPANY: Final = re.compile(r"[A-Za-z0-9_-]{1,64}")  # the Control Plane's company id rule
_MAX_BODY: Final = 16_384
_CACHE_SECONDS: Final = 30.0  # matches the Control Plane's `private, max-age=30` on a record
_CACHE_LIMIT: Final = 4_096


@dataclass(frozen=True)
class Bound:
    repo: str
    company_id: str | None


@dataclass(frozen=True)
class Unbound:
    message: str = NO_REPOSITORY


@dataclass(frozen=True)
class Unknown:
    message: str = LOOKUP_FAILED


type RoomBinding = Bound | Unbound | Unknown


class RoomRepositoryLookup(Protocol):
    async def lookup(self, workspace_id: int, room_id: str) -> RoomBinding: ...


def parse_binding(status: int, payload: object, room_id: str) -> RoomBinding:
    """The Control Plane's answer, checked at the boundary. Anything unexpected is unknown."""
    if status == 404:
        if isinstance(payload, dict) and payload.get("code") == "room_not_bound":
            return Unbound()
        return Unknown()
    if status != 200 or not isinstance(payload, dict):
        return Unknown()
    repo, company = payload.get("repository"), payload.get("company_id")
    if (
        payload.get("schema_version") != 1
        or payload.get("room_id") != room_id
        or not isinstance(repo, str)
        or not REPOSITORY.fullmatch(repo)
        or not isinstance(company, str)
        or not _COMPANY.fullmatch(company)
    ):
        return Unknown()
    return Bound(repo.lower(), company)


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


class ControlPlaneRoomRepositories:
    """`GET /internal/neutral/workspaces/{workspace}/rooms/{room}/verification-repository`."""

    def __init__(
        self, origin: str, token: str, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.origin = origin.rstrip("/")
        self._token = token
        self.transport = transport

    def __repr__(self) -> str:
        return f"ControlPlaneRoomRepositories({self.origin!r})"

    async def lookup(self, workspace_id: int, room_id: str) -> RoomBinding:
        path = (
            f"/internal/neutral/workspaces/{workspace_id}/rooms/{quote(room_id, safe='')}"
            "/verification-repository"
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
                            return Unknown()
                    status = response.status_code
            payload = json.loads(body) if body else None
        except (httpx.HTTPError, ValueError, UnicodeError):
            return Unknown()
        return parse_binding(status, payload, room_id)


class FixedRoomBinding:
    """The same answer for every room: the dev-only repository, or why none can be read."""

    def __init__(self, binding: RoomBinding) -> None:
        self.binding = binding

    async def lookup(self, workspace_id: int, room_id: str) -> RoomBinding:  # noqa: ARG002 — one answer for every room
        return self.binding


def lookup_from_env() -> RoomRepositoryLookup:
    """Read at the point of use so a configuration change applies without a restart."""
    origin = os.environ.get(CONTROL_PLANE_URL_ENV, "").strip()
    if origin:
        token = os.environ.get(CONTROL_PLANE_TOKEN_ENV, "").strip()
        if not _valid_origin(origin) or not token:
            return FixedRoomBinding(Unknown())
        return ControlPlaneRoomRepositories(origin, token)
    dev_repo = os.environ.get(DEV_ONLY_REPO_ENV, "").strip()
    if REPOSITORY.fullmatch(dev_repo):
        return FixedRoomBinding(Bound(dev_repo, None))
    return FixedRoomBinding(Unbound())


_MAX_SIDE_CHAT_DEPTH: Final = 8


def room_id_of(
    conversation: Conversation, get_conversation: Callable[[str], Conversation | None]
) -> str | None:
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
            return conversation.id
        parent = get_conversation(conversation.side_chat_parent_id)
        if parent is None:
            return None
        conversation = parent
    return None


# custom-lint: disable-next=workspace-scoped-cache -- the key holds the workspace id
_cache: dict[tuple[str, int, str], tuple[float, Bound | Unbound]] = {}


def clear_cache() -> None:
    _cache.clear()


async def room_binding(
    room_id: str, lookup: RoomRepositoryLookup | None = None, *, fresh: bool = False
) -> RoomBinding:
    """The room's repository in the current workspace. A failed lookup is never cached."""
    lookup = lookup if lookup is not None else lookup_from_env()
    workspace_id = current_workspace_id()
    if isinstance(lookup, FixedRoomBinding) and workspace_id != DEFAULT_WORKSPACE_ID:
        # One repository for every room is a single-company local setup, never multi-tenant.
        return Unbound() if isinstance(lookup.binding, Bound) else lookup.binding
    if not isinstance(lookup, ControlPlaneRoomRepositories):
        return await lookup.lookup(workspace_id, room_id)
    key = (lookup.origin, workspace_id, room_id)
    now = time.monotonic()
    cached = _cache.get(key)
    if cached is not None and cached[0] > now and not fresh:
        return cached[1]
    binding = await lookup.lookup(workspace_id, room_id)
    _cache.pop(key, None)
    if not isinstance(binding, Unknown):
        if len(_cache) >= _CACHE_LIMIT:
            _cache.clear()
        _cache[key] = (now + _CACHE_SECONDS, binding)
    return binding
