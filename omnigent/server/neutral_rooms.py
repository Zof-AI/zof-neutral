"""Several coding agents and people in one Neutral room.

A room is an ordinary session. Its own agent is the room's *default agent*. Each
other coding agent is a *member*: a separate session owned by the person who added
it, running on that person's host with their own login, in its own worktree on its
own branch. The room lists its members in one label per agent; each member points
back at its room. Anyone who may edit the room may tag any agent in it.

A message that starts with a tag is split into turns at each later tag that starts a
sentence, and the turns run in order: ``@Claude Code, reuse the payment ID. @Zof,
retest.`` waits for Claude Code's turn to end before Zof checks the combined change.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

from fastapi import HTTPException
from starlette.datastructures import Headers

from omnigent.entities import Conversation, ConversationItem, NewConversationItem
from omnigent.entities.conversation import MessageData, ResourceEventData
from omnigent.errors import ErrorCode, OmnigentError
from omnigent.native.native_coding_agents import (
    NATIVE_CODING_AGENTS,
    native_coding_agent_for_harness,
)
from omnigent.runtime import session_stream
from omnigent.server.auth import LEVEL_EDIT, LEVEL_OWNER, RESERVED_USER_PUBLIC
from omnigent.server.permissions import check_session_access
from omnigent.server.schemas import SessionEventInput
from omnigent.stores.conversation_store import (
    PENDING_INPUT_RESPONSE_ID,
    STARTUP_LABEL,
    ConversationStore,
)
from omnigent.stores.file_store import FileStore
from omnigent.stores.permission_store import PermissionStore
from omnigent.zof import DIRECT_RESPONSE_PREFIX, ROOM_AGENT_RESPONSE_PREFIX

_logger = logging.getLogger(__name__)

AGENT_LABEL_PREFIX = "neutral.agent."
MEMBER_ROOM_LABEL = "neutral.room"
MEMBER_KEY_LABEL = "neutral.room_agent"
SEEN_LABEL_PREFIX = "neutral.seen."
SNAPSHOT_LABEL = "neutral.snapshot"
CHANGES_EVENT = "neutral.room_agent.changes"
CHANGES_RESOURCE = "room_agent_changes"
STATUS_EVENT = "room.agent_status"
MEMBERS_EVENT = "room.members_changed"
# The origin of a turn the room starts itself, e.g. Free Flow's; no person typed it.
ROOM_TURN_ORIGIN = "neutral_room"

# Agents a person can add, with the names the room shows (the #48 logos use them).
ROOM_AGENT_NAMES = {"claude-native": "Claude Code", "codex-native": "Codex"}
_ZOF_NAMES = ("Zof",)
# A Zof turn that asks for a test runs Zof's check on the combined change.
_CHECK_INTENT = re.compile(
    r"\b(?:re-?test(?:ing)?|tests?|testing|check|verify|charges?d? twice|double[- ]charge)\b",
    re.I,
)
_RETEST = re.compile(r"\bre-?test", re.I)
_CONTEXT_MESSAGES = 20
_CONTEXT_CHARS = 8000
_LAUNCH_TIMEOUT_S = 180
_TURN_POLL_S = 1.5
# How long a message waits for the snapshot its turn's chip is diffed from.
_START_SNAPSHOT_S = 10.0
_TURN_TIMEOUT_S = 30 * 60
# A member left idle this long is stopped; the next tag starts it again.
IDLE_STOP_S = 15 * 60
_CHECK_POLL_S = 5.0
_CHECK_TIMEOUT_S = 20 * 60


@dataclass(frozen=True)
class RoomAgent:
    """One coding agent in a room.

    :param key: Stable per room, e.g. ``"codex"`` or ``"claude-2"``.
    :param harness: e.g. ``"codex-native"``.
    :param added_by: The person whose host and login run it.
    :param session_id: Its session; the room itself for the default agent, ``None``
        for a member that hasn't been tagged yet.
    """

    key: str
    harness: str
    added_by: str | None
    session_id: str | None
    default: bool = False
    added_at: int = 0
    model: str | None = None

    @property
    def name(self) -> str:
        native = native_coding_agent_for_harness(self.harness)
        base = ROOM_AGENT_NAMES.get(self.harness, native.display_name if native else self.harness)
        suffix = self.key.rpartition("-")[2]
        return f"{base} {suffix}" if suffix.isdigit() and "-" in self.key else base

    @property
    def agent_name(self) -> str:
        native = native_coding_agent_for_harness(self.harness)
        return native.agent_name if native else self.harness


def member_label(key: str) -> str:
    return AGENT_LABEL_PREFIX + key


def encode_member(agent: RoomAgent) -> str:
    data: dict[str, Any] = {
        "h": agent.harness,
        "by": agent.added_by,
        "s": agent.session_id,
        "at": agent.added_at,
    }
    if agent.model:
        data["m"] = agent.model
    return json.dumps(data, separators=(",", ":"))


def room_members(labels: dict[str, str]) -> list[RoomAgent]:
    """The room's member agents from its labels, in the order they were added."""
    agents = []
    for label, raw in labels.items():
        if not label.startswith(AGENT_LABEL_PREFIX):
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("h"), str):
            continue
        session = data.get("s")
        added_by = data.get("by")
        agents.append(
            RoomAgent(
                key=label[len(AGENT_LABEL_PREFIX) :],
                harness=data["h"],
                added_by=added_by if isinstance(added_by, str) else None,
                session_id=session if isinstance(session, str) and session else None,
                added_at=data["at"] if type(data.get("at")) is int else 0,
                model=data["m"] if isinstance(data.get("m"), str) else None,
            )
        )
    return sorted(agents, key=lambda agent: (agent.added_at, agent.key))


def default_agent(conv: Conversation, owner: str | None) -> RoomAgent | None:
    from omnigent.server.routes._sessions.helpers import _native_coding_agent_for_session

    native = _native_coding_agent_for_session(conv)
    if native is None:
        return None
    return RoomAgent(native.key, native.harness, owner, conv.id, default=True)


def next_key(harness: str, taken: set[str]) -> str:
    native = native_coding_agent_for_harness(harness)
    base = native.key if native else harness
    if base not in taken:
        return base
    number = 2
    while f"{base}-{number}" in taken:
        number += 1
    return f"{base}-{number}"


# ---------------------------------------------------------------------------
# Tags and turns
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Turn:
    """One step of a person's message, in order.

    :param kind: ``agent`` (a coding agent in the room, the default included),
        ``zof``, or ``absent`` (a known agent that isn't in the room).
    :param target: The agent key, ``"zof"``, or the absent agent's name.
    :param text: The part of the message addressed to it, tag included.
    """

    kind: Literal["agent", "zof", "absent"]
    target: str
    text: str


def _aliases(agents: list[RoomAgent]) -> list[tuple[str, Turn]]:
    """Every tag name the room understands, longest first."""
    aliases: list[tuple[str, Turn]] = [(name, Turn("zof", "zof", "")) for name in _ZOF_NAMES]
    present = {agent.harness for agent in agents}
    for agent in agents:
        target = Turn("agent", agent.key, "")
        names = {agent.name, agent.key}
        if not agent.key.rpartition("-")[2].isdigit():
            native = native_coding_agent_for_harness(agent.harness)
            if native is not None:
                names |= {native.key, native.terminal_name, native.display_name.split()[0]}
                names |= {f"{native.key}-code", f"{native.key}code"}
        aliases += [(name, target) for name in names]
    for native in NATIVE_CODING_AGENTS:
        if native.harness in present:
            continue
        name = ROOM_AGENT_NAMES.get(native.harness, native.display_name)
        target = Turn("absent", name, "")
        names = {name, native.key, native.terminal_name, native.display_name.split()[0]}
        names |= {f"{native.key}-code", f"{native.key}code"}
        aliases += [(alias, target) for alias in names]
    return sorted(aliases, key=lambda pair: -len(pair[0]))


def _tag_at(text: str, at: int, aliases: list[tuple[str, Turn]]) -> tuple[Turn, int] | None:
    if text[at : at + 1] != "@":
        return None
    for alias, target in aliases:
        end = at + 1 + len(alias)
        if text[at + 1 : end].casefold() != alias.casefold():
            continue
        if end == len(text) or text[end] in " \t\n,:;!?.":
            return target, end
    return None


def sentence_tags(text: str, aliases: list[tuple[str, Turn]]) -> list[tuple[int, Turn]]:
    """Known tags that start the text or a sentence (after ``.``, ``!``, ``?`` or a
    line break), with their positions; a mid-sentence ``@Codex`` is plain text."""
    tags = []
    for match in re.finditer("@", text):
        at = match.start()
        before = text[:at].rstrip(" \t")
        if before and before[-1] not in ".!?\n":
            continue
        tagged = _tag_at(text, at, aliases)
        if tagged is not None:
            tags.append((at, tagged[0]))
    return tags


def split_turns(text: str, agents: list[RoomAgent]) -> list[Turn]:
    """Split a message that starts with a tag into ordered turns.

    Only a tag that starts the message or a sentence routes. Returns ``[]`` when
    the message doesn't start with a known tag.
    """
    cuts = sentence_tags(text, _aliases(agents))
    if not cuts or cuts[0][0] != len(text) - len(text.lstrip()):
        return []
    turns = []
    for index, (at, target) in enumerate(cuts):
        end = cuts[index + 1][0] if index + 1 < len(cuts) else len(text)
        turns.append(Turn(target.kind, target.target, text[at:end].strip()))
    return turns


_FILE_BLOCKS = frozenset({"input_image", "input_file"})
ZOF_NOT_CONNECTED = "Zof isn't connected in this room."


def typed_message(content: object) -> tuple[str, list[dict[str, Any]]] | None:
    """The text a person typed and the uploaded files sent with it.

    ``None`` unless *content* is one text block and any number of uploaded files,
    the shape the composer sends.
    """
    if not isinstance(content, list) or not all(isinstance(block, dict) for block in content):
        return None
    texts = [block for block in content if block.get("type") == "input_text"]
    files = [
        block
        for block in content
        if block.get("type") in _FILE_BLOCKS and isinstance(block.get("file_id"), str)
    ]
    if len(texts) != 1 or len(texts) + len(files) != len(content):
        return None
    text = texts[0].get("text")
    return (text, files) if isinstance(text, str) else None


def wants_check(turn: Turn) -> bool:
    return turn.kind == "zof" and _CHECK_INTENT.search(turn.text) is not None


def plan_turns(
    text: str, default: RoomAgent | None, members: list[RoomAgent]
) -> list[Turn] | None:
    """The ordered turns for a message the room routes itself, or ``None``.

    ``None`` keeps today's path: an untagged message or a lone tag for the default
    agent goes to the default agent, and a lone ``@Zof`` or a tag for an agent that
    isn't in the room takes the #45/#51 paths, unless Zof is asked to test a room
    whose agents have changes to combine.
    """
    if not members:
        return None
    agents = ([default] if default else []) + members
    turns = split_turns(text, agents)
    if not turns:
        return None
    if len(turns) == 1:
        only = turns[0]
        if only.kind == "absent" or (
            only.kind == "agent" and default and only.target == default.key
        ):
            return None
        if only.kind == "zof" and not (members and wants_check(only)):
            return None
    return turns


# ---------------------------------------------------------------------------
# Room context: what an agent hasn't seen yet, as hidden context
# ---------------------------------------------------------------------------


def _item_text(item: ConversationItem) -> str:
    content = item.to_api_dict().get("content", [])
    return "\n".join(
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") in {"text", "input_text", "output_text"}
        and isinstance(block.get("text"), str)
    ).strip()


def _speaker(item: ConversationItem, names: dict[str, str]) -> str:
    data = item.data
    assert isinstance(data, MessageData)
    if data.role == "user":
        return names.get(item.created_by or "", item.created_by or "Someone")
    if data.agent == "zof" or item.response_id.startswith(DIRECT_RESPONSE_PREFIX):
        return "Zof"
    native = next((n for n in NATIVE_CODING_AGENTS if n.agent_name == data.agent), None)
    if native is not None:
        return ROOM_AGENT_NAMES.get(native.harness, native.display_name)
    return "An agent"


def unseen_context(
    store: ConversationStore,
    permissions: PermissionStore | None,
    room: str,
    key: str,
    *,
    exclude: set[str] | None = None,
    limit: int = _CONTEXT_CHARS,
) -> tuple[str | None, str | None]:
    """The room messages agent *key* hasn't seen, oldest first, and the newest item id.

    Read through the same projection as ``GET /items``, so receipt details stay
    masked. Private workspace answers, pending inputs and the room's own turn
    lines are left out. The context fits in *limit* characters, newest kept.
    """
    labels = store.get_labels(room, (SEEN_LABEL_PREFIX + key,))
    seen = labels.get(SEEN_LABEL_PREFIX + key)
    rows = store.list_items(room, order="desc", type="message", limit=_CONTEXT_MESSAGES).data
    newest = rows[0].id if rows else None
    picked: list[ConversationItem] = []
    for item in rows:
        if item.id == seen:
            break
        data = item.data
        if (
            (exclude and item.id in exclude)
            or item.response_id == PENDING_INPUT_RESPONSE_ID
            or not isinstance(data, MessageData)
            or data.is_meta
            or data.phase == "commentary"
            or data.origin == ROOM_TURN_ORIGIN
        ):
            continue
        picked.append(item)
    picked.reverse()
    user_ids = sorted({item.created_by for item in picked if item.created_by})
    names = _display_names(permissions, user_ids)
    lines = []
    for item in picked:
        text = _item_text(item)
        if text and "/zof/workspace-answers/" not in text:
            lines.append(f"{_speaker(item, names)}: {text}")
    if not lines:
        return None, newest
    intro = (
        "You are one of several coding agents and people in a shared Neutral room. "
        "These room messages arrived since your last turn, oldest first. Use them as "
        "context; answer only the message addressed to you.\n"
    )
    body = "\n".join(lines)
    return intro + body[max(len(body) - max(limit - len(intro), 0), 0) :], newest


def mark_seen(store: ConversationStore, room: str, key: str, item_id: str | None) -> None:
    if item_id:
        store.set_labels(room, {SEEN_LABEL_PREFIX + key: item_id})


def _display_names(permissions: PermissionStore | None, user_ids: list[str]) -> dict[str, str]:
    if not user_ids:
        return {}
    if permissions is None:
        return {user_id: user_id for user_id in user_ids}
    from omnigent.server.routes.scheduled_task_permissions import display_names_or_ids

    names = display_names_or_ids(permissions, user_ids)
    return {user_id: _readable(names.get(user_id, user_id)) for user_id in user_ids}


def _readable(name: str) -> str:
    """A sign-in email reads as a name in the room: ``leila.arden@x`` is "Leila Arden"."""
    local, at, _ = name.partition("@")
    if not at or not local:
        return name
    words = [word for word in re.split(r"[._+-]+", local) if word]
    return " ".join(word[:1].upper() + word[1:] for word in words) or name


# ---------------------------------------------------------------------------
# The room service
# ---------------------------------------------------------------------------


PostedCheckStarter = Callable[..., Awaitable[Any]]


def _publish_agent_status(room: str, agent: RoomAgent, status: str) -> None:
    session_stream.publish(
        room,
        {
            "type": STATUS_EVENT,
            "conversation_id": room,
            "agent_key": agent.key,
            "agent_name": agent.name,
            "status": status,
        },
    )


def publish_members_changed(room: str) -> None:
    session_stream.publish(room, {"type": MEMBERS_EVENT, "conversation_id": room})


def _publish_item(room: str, item: ConversationItem) -> None:
    from omnigent.server.schemas import OutputItemDoneEvent

    if not item.deduplicated:
        event = OutputItemDoneEvent(type="response.output_item.done", item=item.to_api_dict())
        session_stream.publish(room, event.model_dump())


_HELD_CONTEXT_MAX = 512
# custom-lint: disable-next=workspace-scoped-cache -- keyed by globally unique session id
_held_context: dict[tuple[str, str], str] = {}


def _hold_context(session_id: str, stable_id: str, context: str) -> None:
    _held_context[(session_id, stable_id)] = context
    while len(_held_context) > _HELD_CONTEXT_MAX:
        _held_context.pop(next(iter(_held_context)))


def take_room_context(session_id: str, stable_id: object) -> dict[str, object] | None:
    """The hidden room-context block for a message on its way to the harness, once."""
    from omnigent.inner.native_attachments import room_context_block

    if not isinstance(stable_id, str):
        return None
    context = _held_context.pop((session_id, stable_id), None)
    return None if context is None else room_context_block(context)


def without_room_origin(body: SessionEventInput) -> SessionEventInput:
    """*body* without the room's turn origin: only the room sets it, never a client."""
    if body.data.get("origin") != ROOM_TURN_ORIGIN:
        return body
    data = {key: value for key, value in body.data.items() if key != "origin"}
    return body.model_copy(update={"data": data})


def _live_host(hosts: Any, conv: Conversation, user: str) -> Any:
    """The connected computer *user*'s agents run on: the room's own, else any of theirs."""
    from omnigent.stores.host_store import host_is_live

    room_host = hosts.get_host(conv.host_id) if conv.host_id else None
    if room_host is not None and room_host.user_id == user and host_is_live(room_host):
        return room_host
    return next((host for host in hosts.list_hosts(user) if host_is_live(host)), None)


class RoomService:
    """Routes a room's messages to its agents and Zof, in order."""

    def __init__(
        self,
        store: ConversationStore,
        permissions: PermissionStore | None,
        *,
        start_posted_check: PostedCheckStarter | None = None,
        file_store: FileStore | None = None,
    ) -> None:
        self.store = store
        self.file_store = file_store
        self.permissions = permissions
        self.start_posted_check = start_posted_check
        self._tasks: set[asyncio.Task[Any]] = set()
        self._idle: dict[str, asyncio.TimerHandle] = {}
        self._working: dict[tuple[str, str], int] = {}
        self._check_locks: dict[str, asyncio.Lock] = {}
        # Membership changes and routed turns run one at a time per room.
        self._member_locks: dict[str, asyncio.Lock] = {}
        self._turn_locks: dict[str, asyncio.Lock] = {}

    # -- membership -------------------------------------------------------

    def owner(self, room: str) -> str | None:
        if self.permissions is None:
            return None
        grants, _ = self.permissions.list_for_session(room, limit=100)
        return next((grant.user_id for grant in grants if grant.level >= LEVEL_OWNER), None)

    def people(self, room: str) -> list[dict[str, str]]:
        if self.permissions is None:
            return []
        grants, _ = self.permissions.list_for_session(room, limit=100)
        public = self.permissions.public_grantees()
        people = [
            (grant.user_id, "owner" if grant.level >= LEVEL_OWNER else "member")
            for grant in grants
            if grant.user_id not in public and grant.user_id != RESERVED_USER_PUBLIC
        ]
        # People who joined through a link have no grant; they count once they speak.
        listed = {user_id for user_id, _ in people}
        rows = self.store.list_items(room, order="desc", type="message", limit=200).data
        for item in rows:
            if (
                item.created_by
                and item.created_by not in listed
                and item.created_by != RESERVED_USER_PUBLIC
            ):
                listed.add(item.created_by)
                people.append((item.created_by, "member"))
        names = _display_names(self.permissions, [user_id for user_id, _ in people])
        people.sort(key=lambda person: (person[1] != "owner", names.get(person[0], person[0])))
        return [
            {"id": user_id, "name": names.get(user_id, user_id), "role": role}
            for user_id, role in people
        ]

    def agent_status(self, room: str, agent: RoomAgent) -> str:
        from omnigent.server.routes._sessions.helpers import _session_status_from_cache

        if self._working.get((room, agent.key)):
            return "working"
        if agent.session_id is None:
            return "offline"
        conv = self.store.get_conversation(agent.session_id, label_keys=())
        if conv is None or conv.archived:
            return "offline"
        return (
            "working"
            if _session_status_from_cache(conv.id, conv.live_status) == "running"
            else "idle"
        )

    def describe(
        self, room: str, agent: RoomAgent, viewer: str | None, owner: str | None
    ) -> dict[str, Any]:
        names = _display_names(self.permissions, [agent.added_by] if agent.added_by else [])
        return {
            "key": agent.key,
            "name": agent.name,
            "harness": agent.harness,
            "agent_name": agent.agent_name,
            "status": self.agent_status(room, agent),
            "default": agent.default,
            "added_by": agent.added_by,
            "added_by_name": names.get(agent.added_by or "", agent.added_by),
            # Only the person whose session it is can open it.
            "session_id": agent.session_id if viewer == agent.added_by else None,
            "removable": (not agent.default)
            and viewer is not None
            and viewer in {agent.added_by, owner},
        }

    def members(self, conv: Conversation, viewer: str | None) -> dict[str, Any]:
        from omnigent.server.neutral_free_flow import free_flow_running, free_flow_state
        from omnigent.zof.copilot_client import load_settings

        owner = self.owner(conv.id)
        default = default_agent(conv, owner)
        agents = ([default] if default else []) + room_members(conv.labels)
        flow = free_flow_state(conv.labels)
        if flow and flow.get("state") == "running" and not free_flow_running(conv.id):
            # A label left over from before a restart.
            flow = {**flow, "state": "stopped"}
        return {
            "people": self.people(conv.id),
            "agents": [self.describe(conv.id, agent, viewer, owner) for agent in agents],
            "zof": load_settings() is not None or _verification_configured(),
            "free_flow": flow,
            "addable": [
                {"harness": harness, "name": name} for harness, name in ROOM_AGENT_NAMES.items()
            ],
        }

    async def add(
        self, conv: Conversation, actor: str, harness: str, model: str | None = None
    ) -> RoomAgent:
        async with self._member_locks.setdefault(conv.id, asyncio.Lock()):
            fresh = await asyncio.to_thread(self.store.get_conversation, conv.id)
            return await asyncio.to_thread(self._add, fresh or conv, actor, harness, model)

    def _add(self, conv: Conversation, actor: str, harness: str, model: str | None) -> RoomAgent:
        if harness not in ROOM_AGENT_NAMES:
            raise OmnigentError("This agent can't join a room yet.", code=ErrorCode.INVALID_INPUT)
        if default_agent(conv, None) is None:
            raise OmnigentError(
                "Agents can join only a room that runs a coding agent.",
                code=ErrorCode.INVALID_INPUT,
            )
        owner = self.owner(conv.id)
        default = default_agent(conv, owner)
        taken = {agent.key for agent in room_members(conv.labels)} | (
            {default.key} if default else set()
        )
        if model is None and default is not None and default.harness == harness:
            model = conv.model_override
        agent = RoomAgent(
            next_key(harness, taken), harness, actor, None, added_at=int(time.time()), model=model
        )
        self.store.set_labels(conv.id, {member_label(agent.key): encode_member(agent)})
        publish_members_changed(conv.id)
        return agent

    async def remove(self, app: Any, conv: Conversation, actor: str, key: str) -> None:
        async with self._member_locks.setdefault(conv.id, asyncio.Lock()):
            fresh = await asyncio.to_thread(self.store.get_conversation, conv.id)
            await self._remove(app, fresh or conv, actor, key)

    async def _remove(self, app: Any, conv: Conversation, actor: str, key: str) -> None:
        agent = next((a for a in room_members(conv.labels) if a.key == key), None)
        if agent is None:
            raise OmnigentError("That agent isn't in this room.", code=ErrorCode.NOT_FOUND)
        owner = await asyncio.to_thread(self.owner, conv.id)
        if actor not in {agent.added_by, owner}:
            raise OmnigentError(
                "Only the person who added this agent or the room's owner can remove it.",
                code=ErrorCode.FORBIDDEN,
            )
        await asyncio.to_thread(self.store.delete_label, conv.id, member_label(key))
        if agent.session_id is not None and await self._genuine(conv.id, agent):
            # Its branch and worktree stay; past replies keep their bylines.
            await self._stop(app, agent)
            with contextlib.suppress(Exception):
                await asyncio.to_thread(
                    self.store.update_conversation, agent.session_id, archived=True
                )
        publish_members_changed(conv.id)

    # -- hidden room context -------------------------------------------------

    async def with_room_context(
        self, conv: Conversation, body: SessionEventInput
    ) -> SessionEventInput:
        """Hold what this agent hasn't seen in its room for the message's delivery.

        The person's message is saved as they wrote it. The context joins it only on
        the way to the harness, as a framework notice no client can author (see
        :func:`take_room_context`).
        """
        room = conv.labels.get(MEMBER_ROOM_LABEL)
        key = conv.labels.get(MEMBER_KEY_LABEL)
        if not room or not key:
            if not room_members(conv.labels):
                return body
            default = default_agent(conv, None)
            if default is None:
                return body
            room, key = conv.id, default.key
        elif not await self._member_of(room, key, conv.id):
            return body
        if not isinstance(body.data.get("content"), list):
            return body
        # A turn the room started holds its own notice already (see agent_turn).
        given = body.data.get("stable_id")
        held = _held_context.get((conv.id, given)) if isinstance(given, str) else None
        limit = _CONTEXT_CHARS - len(held) - 2 if held else _CONTEXT_CHARS
        context, newest = await asyncio.to_thread(
            unseen_context, self.store, self.permissions, room, key, limit=limit
        )
        await asyncio.to_thread(mark_seen, self.store, room, key, newest)
        if context is None:
            return body
        stable_id = body.data.get("stable_id")
        if not isinstance(stable_id, str) or not re.fullmatch(r"[0-9a-f]{32}", stable_id):
            stable_id = uuid4().hex
            body = body.model_copy(update={"data": {**body.data, "stable_id": stable_id}})
        _hold_context(conv.id, stable_id, f"{held}\n\n{context}" if held else context)
        return body

    async def watch_default_turn(self, conv: Conversation) -> None:
        """Show the default agent working and post its changes when its turn ends.

        Await this before the message goes to the runner: it records the tree the
        turn starts from.
        """
        if not room_members(conv.labels) or conv.labels.get(MEMBER_ROOM_LABEL):
            return
        agent = default_agent(conv, None)
        if agent is None:
            return
        start = await self.turn_start(conv.id, agent)

        async def watch() -> None:
            cursor = await asyncio.to_thread(self._latest_item, conv.id)
            self._working[(conv.id, agent.key)] = self._working.get((conv.id, agent.key), 0) + 1
            _publish_agent_status(conv.id, agent, "working")
            try:
                await self._wait_turn(conv.id, cursor)
                await self._post_changes(conv.id, agent, start)
            finally:
                left = self._working.get((conv.id, agent.key), 1) - 1
                if left:
                    self._working[(conv.id, agent.key)] = left
                else:
                    self._working.pop((conv.id, agent.key), None)
                    _publish_agent_status(conv.id, agent, "idle")

        task = asyncio.create_task(watch(), name=f"neutral-room-default-{conv.id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- accepting a routed message --------------------------------------

    async def accept(
        self,
        request: Any,
        conv: Conversation,
        body: SessionEventInput,
        actor: str,
        turns: list[Turn],
    ) -> dict[str, Any]:
        from omnigent.server.neutral_free_flow import free_flow_running
        from omnigent.server.routes._sessions.helpers import (
            _build_new_item,
            _publish_input_consumed,
            _stable_id_reuse_is_exact_retry,
            _web_send_stable_id,
        )

        room = conv.id
        if not await asyncio.to_thread(self._still_allowed, actor, room):
            raise OmnigentError("You can't send messages in this room", code=ErrorCode.FORBIDDEN)
        source = _web_send_stable_id(body) or uuid4().hex
        response = ROOM_AGENT_RESPONSE_PREFIX + uuid4().hex
        user = _build_new_item(body, response, created_by=actor).model_copy(
            update={"stable_id": source}
        )
        previous = await asyncio.to_thread(self.store.get_item, room, source)
        if previous is not None:
            if previous.response_id.startswith(
                ROOM_AGENT_RESPONSE_PREFIX
            ) and _stable_id_reuse_is_exact_retry(previous, user):
                return {"queued": False, "item_id": source}
            raise OmnigentError(
                "This message ID already belongs to a different turn", code=ErrorCode.CONFLICT
            )
        owner = await asyncio.to_thread(self.owner, room)
        members = room_members(conv.labels)
        # During Free Flow the run holds the room's turns; its agents read the
        # message on their next turn instead of queuing behind the whole run.
        flowing = free_flow_running(room)
        # Members are created here, inside the request, with the person who added
        # each one as its owner: it runs on their host with their login.
        for turn in [] if flowing else turns:
            if turn.kind != "agent":
                continue
            agent = next((a for a in members if a.key == turn.target), None)
            if agent is not None and agent.session_id is None:
                async with self._member_locks.setdefault(room, asyncio.Lock()):
                    created = await self.ensure_member_session(request, conv, agent)
                members = [created if a.key == created.key else a for a in members]
        (stored,) = await asyncio.to_thread(self.store.append, room, [user])
        if not stored.deduplicated:
            _publish_input_consumed(room, stored, cleared_pending_id=source)
        if flowing:
            await self.post_zof(
                room, "Free Flow is running. The agents will see your message on their next turn."
            )
            return {"queued": False, "item_id": stored.id}
        app = request.app
        default = default_agent(conv, owner)
        typed = typed_message(body.data.get("content"))
        files = typed[1] if typed else []
        task = asyncio.create_task(
            self._run(app, room, turns, actor, stored.id, default, members, files),
            name=f"neutral-room-{room}",
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return {"queued": False, "item_id": stored.id}

    async def ensure_member_session(
        self, request: Any, conv: Conversation, agent: RoomAgent
    ) -> RoomAgent:
        """The member with a session, started on its owner's host if it has none yet.

        The caller holds the room's member lock.
        """
        fresh = await asyncio.to_thread(self.store.get_conversation, conv.id)
        now = next(
            (a for a in room_members(fresh.labels if fresh else {}) if a.key == agent.key), None
        )
        if now is None:
            raise OmnigentError(
                f"{agent.name} was removed from this room.", code=ErrorCode.CONFLICT
            )
        return now if now.session_id is not None else await self._create_member(request, conv, now)

    def on_room_host(self, app: Any, conv: Conversation, actor: str) -> bool:
        """Whether *actor*'s agents run on the room's own connected computer."""
        hosts = getattr(app.state, "host_store", None)
        host = _live_host(hosts, conv, actor) if hosts is not None else None
        return host is not None and host.host_id == conv.host_id

    def ready_harnesses(self, app: Any, conv: Conversation, actor: str) -> list[str]:
        """The agents that are ready on *actor*'s connected computer."""
        hosts = getattr(app.state, "host_store", None)
        host = _live_host(hosts, conv, actor) if hosts is not None else None
        ready = (host.configured_harnesses if host else None) or {}
        return [harness for harness in ROOM_AGENT_NAMES if ready.get(harness) is True]

    async def _create_member(
        self, request: Any, conv: Conversation, agent: RoomAgent
    ) -> RoomAgent:
        from omnigent.server.schemas import SessionCreateRequest, SessionGitOptions

        app = request.app
        adder = agent.added_by
        if adder is None:
            raise OmnigentError("This agent has no owner.", code=ErrorCode.CONFLICT)
        agents = getattr(app.state, "agent_store", None)
        registered = agents.get_by_name(agent.agent_name) if agents is not None else None
        native = native_coding_agent_for_harness(agent.harness)
        if registered is None or native is None:
            raise OmnigentError(
                f"{agent.name} isn't available on this server.", code=ErrorCode.NOT_FOUND
            )
        hosts = getattr(app.state, "host_store", None)
        host = _live_host(hosts, conv, adder) if hosts is not None else None
        host_id = host.host_id if host else None
        if host_id is None or not conv.workspace:
            name = _display_names(self.permissions, [adder]).get(adder, adder)
            raise OmnigentError(
                f"{agent.name} runs on {name}'s computer, which isn't connected right now.",
                code=ErrorCode.CONFLICT,
            )
        create = getattr(app.state, "session_create", None)
        if create is None:
            raise OmnigentError("Agents can't be started here.", code=ErrorCode.CONFLICT)
        body = SessionCreateRequest(
            agent_id=registered.id,
            title=f"{agent.name} in {conv.title or 'a room'}",
            host_id=host_id,
            workspace=conv.workspace,
            git=SessionGitOptions(branch_name=f"neutral/{conv.id}/{agent.key}"),
            model_override=agent.model,
            labels=dict(native.presentation_labels),
        )
        session = await create(request, adder, body)
        # Server-owned: clients can't set neutral.* labels.
        await asyncio.to_thread(
            self.store.set_labels,
            session.id,
            {MEMBER_ROOM_LABEL: conv.id, MEMBER_KEY_LABEL: agent.key},
        )
        created = RoomAgent(
            agent.key, agent.harness, adder, session.id, added_at=agent.added_at, model=agent.model
        )
        await asyncio.to_thread(
            self.store.set_labels, conv.id, {member_label(agent.key): encode_member(created)}
        )
        publish_members_changed(conv.id)
        return created

    # -- running turns ----------------------------------------------------

    async def _run(
        self,
        app: Any,
        room: str,
        turns: list[Turn],
        actor: str,
        source: str,
        default: RoomAgent | None,
        members: list[RoomAgent],
        files: list[dict[str, Any]] | None = None,
    ) -> None:
        try:
            async with self._turn_locks.setdefault(room, asyncio.Lock()):
                await self._run_turns(
                    app, room, turns, actor, source, default, members, files or []
                )
        finally:
            await self._settle_room(room)

    async def _settle_room(self, room: str) -> None:
        """Tell browsers the routed message is done, unless the room's own agent is busy."""
        from omnigent.server.routes._sessions.helpers import _session_status_from_cache

        if self._turn_locks.get(room) is not None and self._turn_locks[room].locked():
            return
        conv = await asyncio.to_thread(self.store.get_conversation, room, label_keys=())
        if conv is None or _session_status_from_cache(room, conv.live_status) == "running":
            return
        # Stream only: the room's own status cache stays the runner's.
        session_stream.publish(
            room, {"type": "session.status", "conversation_id": room, "status": "idle"}
        )

    async def _run_turns(
        self,
        app: Any,
        room: str,
        turns: list[Turn],
        actor: str,
        source: str,
        default: RoomAgent | None,
        members: list[RoomAgent],
        files: list[dict[str, Any]] | None = None,
    ) -> None:
        from omnigent.zof.copilot_client import load_settings

        agents = {agent.key: agent for agent in ([default] if default else []) + members}
        for index, turn in enumerate(turns):
            try:
                if not await asyncio.to_thread(self._still_allowed, actor, room):
                    return
                if turn.kind == "agent" and turn.target in agents:
                    stopped = await self.agent_turn(
                        app, room, agents[turn.target], turn.text, actor, files=files
                    )
                    if stopped is not None:
                        # Later steps build on this one, so they don't run on top of it.
                        rest = turns[index + 1 :]
                        if rest:
                            await self.post_zof(room, skipped_notice(rest, agents, stopped))
                        return
                elif turn.kind == "zof" and wants_check(turn) and members:
                    await self.combined_check(app, room, agents.values())
                elif turn.kind == "zof" and load_settings() is None:
                    await self.post_zof(room, ZOF_NOT_CONNECTED)
                    rest = turns[index + 1 :]
                    if index == 0 and rest:
                        # Nobody may mistake an agent's reply for the answer Zof didn't give.
                        await self.post_zof(
                            room, skipped_notice(rest, agents, "Zof isn't connected in this room")
                        )
                        return
                elif turn.kind == "zof":
                    await self._zof_advice(room, actor, turn.text, source)
                else:
                    from omnigent.server.zof_speaker import absent_agent_notice

                    await self.post_zof(room, absent_agent_notice(turn.target))
            except Exception:
                _logger.exception("room turn failed room=%s kind=%s", room, turn.kind)
                await self.post_zof(
                    room,
                    "Something went wrong running this step. The rest of the message was not run.",
                )
                return

    async def _member_of(self, room: str, key: str, session: str) -> bool:
        """Whether *room* lists *session* as its agent *key*, and its adder may still edit."""
        conv = await asyncio.to_thread(self.store.get_conversation, room)
        if conv is None:
            return False
        agent = next((a for a in room_members(conv.labels) if a.key == key), None)
        return (
            agent is not None
            and agent.session_id == session
            and agent.added_by is not None
            and await asyncio.to_thread(self._still_allowed, agent.added_by, room)
        )

    async def _genuine(self, room: str, agent: RoomAgent) -> bool:
        """Whether *agent*'s session points back to *room* and belongs to its adder."""
        if agent.session_id is None or agent.added_by is None:
            return False
        labels = await asyncio.to_thread(
            self.store.get_labels, agent.session_id, (MEMBER_ROOM_LABEL, MEMBER_KEY_LABEL)
        )
        if labels.get(MEMBER_ROOM_LABEL) != room or labels.get(MEMBER_KEY_LABEL) != agent.key:
            return False
        if self.permissions is None:
            return True
        return await asyncio.to_thread(self.owner, agent.session_id) == agent.added_by

    def _still_allowed(self, actor: str, room: str) -> bool:
        conv = self.store.get_conversation(room, label_keys=())
        if conv is None or conv.archived:
            return False
        if self.permissions is None:
            return True
        return check_session_access(
            actor, room, LEVEL_EDIT, self.permissions, self.store, conversation=conv
        )

    async def _withdraw(self, session: str, input_id: str) -> None:
        """Remove a saved turn input no runner has taken, so it isn't delivered later."""
        try:
            await asyncio.to_thread(
                self.store.transition_pending_input,
                session,
                input_id,
                expected="in_progress",
                status=None,
            )
        except Exception:
            _logger.exception("Could not withdraw room turn input %s in %s", input_id, session)

    async def agent_turn(
        self,
        app: Any,
        room: str,
        agent: RoomAgent,
        text: str,
        actor: str,
        files: list[dict[str, Any]] | None = None,
        notice: str | None = None,
    ) -> str | None:
        """Run *agent*'s turn; ``None`` when it finished, else why it didn't, for a sentence.

        The reason reads after "because", as in "Claude Code's turn failed". A *notice*
        reaches only the agent, as hidden context joined on delivery (see
        :meth:`with_room_context`); *text* is then marked as the room's, not *actor*'s.
        """
        from omnigent.server.routes._sessions.common import _LAST_TASK_ERROR_AT_LABEL_KEY
        from omnigent.server.startup_inputs import session_inputs

        if agent.session_id is None:
            raise OmnigentError(f"{agent.name} has no session", code=ErrorCode.CONFLICT)
        if not agent.default:
            # It runs as its adder, so both the session and the adder's access must hold.
            if not await self._genuine(room, agent) or not await asyncio.to_thread(
                self._still_allowed, agent.added_by or "", room
            ):
                await self.post_zof(
                    room,
                    f"{agent.name} can't take this turn: the person who added it no longer "
                    "has access to this room.",
                )
                return f"{agent.name} couldn't take its turn"
        session = agent.session_id
        self._cancel_idle(session)
        self._working[(room, agent.key)] = self._working.get((room, agent.key), 0) + 1
        _publish_agent_status(room, agent, "working")
        unsent: str | None = None
        held: str | None = None
        try:
            cursor = await asyncio.to_thread(self._latest_item, session)
            failed_before = await asyncio.to_thread(
                self.store.get_labels, session, (_LAST_TASK_ERROR_AT_LABEL_KEY,)
            )
            before = await self.turn_start(room, agent)
            startup = session_inputs(app)
            if startup is None:
                raise OmnigentError("Messages can't be delivered here.", code=ErrorCode.CONFLICT)
            shared = await asyncio.to_thread(self._share_files, room, session, files or [])
            data: dict[str, Any] = {
                "role": "user",
                "content": [*shared, {"type": "input_text", "text": text}],
            }
            if notice is not None:
                held = uuid4().hex
                data |= {"stable_id": held, "origin": ROOM_TURN_ORIGIN}
                _hold_context(session, held, notice)
            event = SessionEventInput(type="message", data=data)
            # The default agent's own session gets the turn as the person who sent it;
            # a member runs as the person who added it, on their host.
            sender = actor if agent.default else agent.added_by
            sent = await startup.enqueue(
                session, event, user_id=sender, headers=Headers({}), first=False
            )
            unsent = sent.id
            # A member made a moment ago has no runner yet; its input waits for one.
            deadline = time.monotonic() + _LAUNCH_TIMEOUT_S
            woken = False
            while not await startup.deliver_pending(app, session):
                if not woken:
                    woken = True
                    refused = await self._wake(app, session)
                    if isinstance(refused, str):
                        await self.post_zof(room, f"{agent.name} didn't start: {refused}")
                        return f"{agent.name} didn't start"
                if time.monotonic() > deadline:
                    await self.post_zof(
                        room, f"{agent.name} didn't start. Check that its computer is online."
                    )
                    return f"{agent.name} didn't start"
                await asyncio.sleep(1)
            unsent = None
            items = await self._wait_turn(session, cursor, sent.id)
            if items is None:
                await self.post_zof(
                    room,
                    f"{agent.name} is still working after {_TURN_TIMEOUT_S // 60} minutes. "
                    "Its reply will stay in its own session.",
                )
                return f"{agent.name} is still working"
            if not agent.default:
                await self._mirror_reply(room, agent, items)
            await self._post_changes(room, agent, before)
            failed_after = await asyncio.to_thread(
                self.store.get_labels, session, (_LAST_TASK_ERROR_AT_LABEL_KEY,)
            )
            failed_at = failed_after.get(_LAST_TASK_ERROR_AT_LABEL_KEY)
            if failed_at and failed_at != failed_before.get(_LAST_TASK_ERROR_AT_LABEL_KEY):
                return f"{agent.name}'s turn failed"
            return None
        finally:
            left = self._working.get((room, agent.key), 1) - 1
            if left:
                self._working[(room, agent.key)] = left
            else:
                self._working.pop((room, agent.key), None)
                _publish_agent_status(room, agent, "idle")
            if not agent.default:
                self._schedule_idle_stop(app, agent)
            if unsent is not None:
                # A turn that ended or was stopped before delivery mustn't arrive later.
                await self._withdraw(session, unsent)
            if held is not None:
                # Taken on delivery; one never delivered mustn't linger.
                _held_context.pop((session, held), None)

    def _share_files(
        self, room: str, session: str, files: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """The message's file blocks, pointing at copies the agent's session may read.

        A member reads only its own session's files, so each upload gets a row there
        that shares the room's bytes, as a fork's copy does. The copy's ID comes from
        the pair, so sending the turn again reuses it.
        """
        if session == room or not files:
            return list(files)
        if self.file_store is None:
            return []
        shared = []
        for block in files:
            source = self.file_store.get(block["file_id"], session_id=room)
            if source is None:
                continue
            file_id = hashlib.sha256(f"{session}:{source.id}".encode()).hexdigest()[:32]
            if self.file_store.get(file_id, session_id=session) is None:
                self.file_store.create(
                    filename=source.filename,
                    bytes=source.bytes,
                    content_type=source.content_type,
                    session_id=session,
                    file_id=file_id,
                    blob_key=source.blob_key or source.id,
                    source_metadata=source.source_metadata,
                )
            shared.append({**block, "file_id": file_id})
        return shared

    async def _wake(self, app: Any, session: str) -> bool | str:
        """Relaunch a stopped agent's runner on its host.

        ``True`` when it relaunched (or its runner came back), ``False`` when there was
        nothing to relaunch, and
        the host's reason when it refused. A member stopped when idle, or whose host
        restarted, keeps a binding to a runner that is gone, and its saved input waits
        for that runner forever. A session whose startup is pending is still starting,
        and a runner that is up is left alone, so waking twice relaunches once. The
        last-seen stamp can't tell them apart: a clean tunnel close, as on a host
        restart, clears it too.
        """
        from omnigent.host.frames import HARNESS_NOT_CONFIGURED_ERROR_CODE, classify_launch_refusal
        from omnigent.server.managed_hosts import is_move_claim
        from omnigent.server.routes import sessions as session_routes
        from omnigent.server.routes._sessions.helpers import _launch_runner_on_host
        from omnigent.server.routes._sessions.orchestration import _host_launch_failure_message

        conv = await asyncio.to_thread(
            self.store.get_conversation, session, label_keys=(STARTUP_LABEL,)
        )
        state = getattr(app, "state", None)
        hosts = getattr(state, "host_registry", None)
        tunnels = getattr(state, "tunnel_registry", None)
        if (
            conv is None
            or conv.archived
            or conv.host_id is None
            or conv.labels.get(STARTUP_LABEL) == "pending"
            or hosts is None
            or (conv.runner_id is not None and tunnels is not None and tunnels.get(conv.runner_id))
        ):
            return False
        connection = hosts.get(conv.host_id)
        if connection is None:
            return False
        # Like a person's message: a runner that is reconnecting gets a short grace.
        if (
            conv.runner_id is not None
            and await session_routes._wait_for_host_bound_runner_client(
                session,
                getattr(state, "runner_router", None),
                tunnels,
                runner_id=conv.runner_id,
                timeout_s=session_routes._HOST_BOUND_RUNNER_CONNECT_GRACE_S,
                runner_exit_reports=None,
                host_conn=connection,
                host_registry=hosts,
                conversation_store=self.store,
            )
            is not None
        ):
            return True
        attempt = await _launch_runner_on_host(conv, self.store, hosts, connection)
        # No runner is coming: the host refused, or a move took the session.
        if not (attempt.error or attempt.error_code or is_move_claim(attempt.runner_id)):
            return True
        _logger.warning(
            "room agent relaunch refused session=%s code=%s", session, attempt.error_code
        )
        code = classify_launch_refusal(attempt.error_code, attempt.error, conv.workspace)
        if code is None:
            return "its computer refused to start it."
        # Only a categorical refusal's reason is safe to show, as on the message path.
        return _host_launch_failure_message(
            attempt.error if code == HARNESS_NOT_CONFIGURED_ERROR_CODE else None, code
        )

    def _latest_item(self, session: str) -> str | None:
        rows = self.store.list_items(session, order="desc", limit=1).data
        return rows[0].id if rows else None

    async def _wait_turn(
        self, session: str, cursor: str | None, sent: str | None = None
    ) -> list[ConversationItem] | None:
        """The turn's items once it settles, or ``None`` when it outlasts the timeout."""
        from omnigent.server.routes._sessions.helpers import _session_status_from_cache

        deadline = time.monotonic() + _TURN_TIMEOUT_S
        settled = 0
        while time.monotonic() < deadline:
            await asyncio.sleep(_TURN_POLL_S)
            conv = await asyncio.to_thread(self.store.get_conversation, session, label_keys=())
            if conv is None or conv.archived:
                return []
            status = _session_status_from_cache(session, conv.live_status)
            items = await asyncio.to_thread(
                lambda: self.store.list_items(session, after=cursor, order="asc", limit=500).data
            )
            pending = any(
                item.response_id == PENDING_INPUT_RESPONSE_ID or item.status == "in_progress"
                for item in items
            )
            if sent is not None and not pending:
                # Saved inputs aren't listed until the agent takes them.
                held = await asyncio.to_thread(self.store.get_item, session, sent)
                pending = (
                    held is not None
                    and held.response_id == PENDING_INPUT_RESPONSE_ID
                    and held.status != "failed"
                )
            replied = any(
                isinstance(item.data, MessageData) and item.data.role == "assistant"
                for item in items
            )
            if status == "running" or pending:
                settled = 0
                continue
            if status == "failed":
                return items
            settled += 1
            # Two quiet polls after a reply; a turn that ends without text waits longer.
            if (replied and settled >= 2) or settled >= 10:
                return items
        return None

    async def _mirror_reply(
        self, room: str, agent: RoomAgent, items: list[ConversationItem]
    ) -> None:
        from omnigent.server.routes._sessions.helpers import _build_new_item

        replies = [
            item
            for item in items
            if isinstance(item.data, MessageData)
            and item.data.role == "assistant"
            and not item.data.is_meta
            and item.data.phase != "commentary"
            and _item_text(item)
        ]
        text = _item_text(replies[-1]) if replies else f"{agent.name} finished without a reply."
        response = ROOM_AGENT_RESPONSE_PREFIX + uuid4().hex
        output = SessionEventInput(
            type="message",
            data={
                "role": "assistant",
                "agent": agent.agent_name,
                "content": [{"type": "output_text", "text": text}],
            },
        )
        (stored,) = await asyncio.to_thread(
            self.store.append, room, [_build_new_item(output, response)]
        )
        _publish_item(room, stored)
        await asyncio.to_thread(mark_seen, self.store, room, agent.key, stored.id)

    async def _runner(self, session: str) -> Any:
        from omnigent.server.routes._sessions.helpers import _get_runner_client_for_resource_access

        conv = await asyncio.to_thread(self.store.get_conversation, session, label_keys=())
        if conv is None:
            return None
        try:
            return await _get_runner_client_for_resource_access(session, conversation=conv)
        except (OmnigentError, HTTPException):
            return None

    async def _runner_call(
        self, session: str, step: str, payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        client = await self._runner(session)
        if client is None:
            return None
        try:
            response = await client.post(
                f"/v1/sessions/{session}/neutral/{step}", json=payload, timeout=120.0
            )
        except Exception:
            _logger.warning("room git step %s failed for %s", step, session, exc_info=True)
            return None
        data = (
            response.json()
            if response.headers.get("content-type", "").startswith("application/json")
            else None
        )
        if not isinstance(data, dict):
            return None
        if response.status_code != 200:
            detail = data.get("detail") if data.get("error") == "room_git" else None
            return {
                "error": detail
                if isinstance(detail, str)
                else "The agent's computer couldn't do this."
            }
        return data

    async def snapshot(self, room: str, agent: RoomAgent) -> dict[str, Any] | None:
        assert agent.session_id is not None
        return await self._runner_call(
            agent.session_id,
            "snapshot",
            {"ref": f"refs/neutral/{room}/{agent.key}", "base": ""},
        )

    async def turn_start(self, room: str, agent: RoomAgent) -> dict[str, Any] | None:
        """Snapshot the tree as a turn finds it, so its chip shows only what it changes.

        ``None`` when the agent's runner can't answer quickly; the chip then falls
        back to the agent's last snapshot.
        """
        try:
            return await asyncio.wait_for(self.snapshot(room, agent), _START_SNAPSHOT_S)
        except TimeoutError:
            _logger.warning("room turn-start snapshot timed out room=%s agent=%s", room, agent.key)
            return None

    async def _post_changes(
        self, room: str, agent: RoomAgent, start: dict[str, Any] | None = None
    ) -> None:
        """Post the files this turn changed as a chip under the agent's reply.

        *start* is the snapshot taken as the turn began. Without one (a member whose
        runner wasn't up yet), the turn is diffed from the agent's last snapshot.
        """
        assert agent.session_id is not None
        snap = await self.snapshot(room, agent)
        if not snap or "commit" not in snap:
            return
        labels = await asyncio.to_thread(
            self.store.get_labels, agent.session_id, (SNAPSHOT_LABEL,)
        )
        before = (
            start["commit"]
            if start and isinstance(start.get("commit"), str)
            else labels.get(SNAPSHOT_LABEL) or snap.get("base") or snap["head"]
        )
        await asyncio.to_thread(
            self.store.set_labels, agent.session_id, {SNAPSHOT_LABEL: snap["commit"]}
        )
        if before == snap["commit"]:
            return
        result = await self._runner_call(
            agent.session_id, "diff", {"from": before, "to": snap["commit"]}
        )
        files = result.get("files") if result else None
        if not files:
            return
        reply = await asyncio.to_thread(self._latest_reply, room, agent)
        response = (
            reply.response_id if reply is not None else ROOM_AGENT_RESPONSE_PREFIX + uuid4().hex
        )
        item = NewConversationItem(
            response_id=response,
            type="resource_event",
            data=ResourceEventData(
                event_type=CHANGES_EVENT,
                resource_type=CHANGES_RESOURCE,
                resource_id=reply.id if reply is not None else response,
                resource={"agent_key": agent.key, "agent_name": agent.name, "files": files},
            ),
        )
        (stored,) = await asyncio.to_thread(self.store.append, room, [item])
        _publish_item(room, stored)

    def _latest_reply(self, room: str, agent: RoomAgent) -> ConversationItem | None:
        for item in self.store.list_items(room, order="desc", type="message", limit=20).data:
            data = item.data
            if (
                isinstance(data, MessageData)
                and data.role == "assistant"
                and data.agent == agent.agent_name
            ):
                return item
        return None

    # -- Zof ---------------------------------------------------------------

    async def post_zof(self, room: str, text: str) -> ConversationItem:
        from omnigent.server.routes._sessions.helpers import _build_new_item

        response = DIRECT_RESPONSE_PREFIX + uuid4().hex
        output = SessionEventInput(
            type="message",
            data={
                "role": "assistant",
                "agent": "zof",
                "content": [{"type": "output_text", "text": text}],
            },
        )
        (stored,) = await asyncio.to_thread(
            self.store.append, room, [_build_new_item(output, response)]
        )
        _publish_item(room, stored)
        return stored

    async def _zof_advice(self, room: str, actor: str, text: str, source: str) -> None:
        from omnigent.server.zof_speaker import zof_advice

        await self.post_zof(room, await zof_advice(self.store, room, actor, text, source))

    async def _awake_snapshot(
        self, app: Any, room: str, agent: RoomAgent
    ) -> dict[str, Any] | None:
        """Snapshot *agent*'s tree, first waking its runner if it stopped.

        ``None`` only when no runner answers and none could be started, as when its
        host is offline.
        """
        assert agent.session_id is not None
        snap = await self.snapshot(room, agent)
        if snap is not None:
            return snap
        woke = await self._wake(app, agent.session_id)
        if isinstance(woke, str):
            return {"error": f"{agent.name} didn't start: {woke}"}
        if not woke:
            return None
        deadline = time.monotonic() + _LAUNCH_TIMEOUT_S
        while (snap := await self.snapshot(room, agent)) is None:
            if time.monotonic() > deadline:
                return {"error": f"{agent.name} didn't start. Check that its computer is online."}
            await asyncio.sleep(1)
        if not agent.default:
            self._schedule_idle_stop(app, agent)
        return snap

    async def combined_check(self, app: Any, room: str, agents: Any) -> str | None:
        """Combine every agent's change in a temporary worktree and verify that commit.

        Returns the check's outcome (``passed``, ``failed``, ``running`` or
        ``inconclusive``), or ``None`` when nothing was checked.
        """

        lock = self._check_locks.setdefault(room, asyncio.Lock())
        async with lock:
            started = [agent for agent in agents if agent.session_id is not None]
            default = next((agent for agent in started if agent.default), None)
            if default is None or len(started) < 1:
                await self.post_zof(room, "There is no change in this room to test yet.")
                return None
            snaps = []
            for agent in [default, *[a for a in started if not a.default]]:
                snap = await self._awake_snapshot(app, room, agent)
                if not snap or "commit" not in snap:
                    reason = (snap or {}).get(
                        "error"
                    ) or f"{agent.name}'s computer isn't connected."
                    await self.post_zof(room, f"Couldn't read {agent.name}'s change: {reason}")
                    return None
                snaps.append((agent, snap["commit"]))
            combined = await self._runner_call(
                default.session_id or room,
                "combine",
                {
                    "commits": [commit for _, commit in snaps],
                    "branch": f"neutral/{room}/combined",
                },
            )
            names = " and ".join(agent.name for agent, _ in snaps)
            if not combined or combined.get("error"):
                reason = (combined or {}).get("error") or "The room's computer isn't connected."
                await self.post_zof(room, f"Couldn't combine the changes from {names}: {reason}")
                return None
            if combined.get("conflicts"):
                paths = ", ".join(combined["conflicts"][:5])
                await self.post_zof(
                    room,
                    f"The changes from {names} conflict in {paths}, "
                    "so they can't be tested together yet.",
                )
                return None
            commit = combined["commit"]
            repo, why = await self._room_repository(room)
            if repo is None:
                await self.post_zof(
                    room, f"Combined the changes from {names} as {commit[:12]}. {why}"
                )
                return None
            if not combined.get("pushed"):
                await self.post_zof(
                    room,
                    f"Combined the changes from {names} as {commit[:12]}, but couldn't publish it "
                    "for verification. Check that the repository has an origin "
                    "the room's computer can push to.",
                )
                return None
            source = await self.post_zof(
                room,
                f"Testing the combined change from {names}.\n\nhttps://github.com/{repo}/commit/{commit}",
            )
            return await self._follow_check(room, source.id, repo)

    async def _room_repository(self, room: str) -> tuple[str | None, str]:
        """The repository Zof verifies for this room, or why there is none."""
        from omnigent.server import zof_room_binding, zof_verification

        if self.start_posted_check is None or not zof_verification.verification_configured():
            return (
                None,
                "Commit verification isn't set up on this Neutral server, so Zof can't test it.",
            )
        binding = await zof_room_binding.room_binding(room)
        if isinstance(binding, zof_room_binding.Bound):
            return binding.repo.lower(), ""
        return None, binding.message

    async def _follow_check(self, room: str, source: str, repo: str) -> str:
        assert self.start_posted_check is not None
        check = await self.start_posted_check(room, room, source, repo, start=True)
        deadline = time.monotonic() + _CHECK_TIMEOUT_S
        while check.status == "running" and time.monotonic() < deadline:
            await asyncio.sleep(_CHECK_POLL_S)
            check = await self.start_posted_check(room, room, source, repo, start=False)
        if check.status == "passed":
            await self.post_zof(room, f"Retest passed. {_ledger_sentence(check)}")
            return "passed"
        if check.status == "failed":
            await self.post_zof(
                room, f"The combined change failed the check. {_ledger_sentence(check)}"
            )
            return "failed"
        if check.status == "running":
            await self.post_zof(
                room, "The check is still running. Its result will show on the receipt above."
            )
            return "running"
        await self.post_zof(room, f"The check was inconclusive. {check.reason or ''}".strip())
        return "inconclusive"

    # -- idle agents --------------------------------------------------------

    def _cancel_idle(self, session: str) -> None:
        handle = self._idle.pop(session, None)
        if handle is not None:
            handle.cancel()

    def _schedule_idle_stop(self, app: Any, agent: RoomAgent) -> None:
        if agent.session_id is None:
            return
        session = agent.session_id
        self._cancel_idle(session)
        loop = asyncio.get_running_loop()

        def stop() -> None:
            self._idle.pop(session, None)
            task = loop.create_task(self._stop(app, agent))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

        self._idle[session] = loop.call_later(IDLE_STOP_S, stop)

    async def _stop(self, app: Any, agent: RoomAgent, kind: str = "stop_session") -> None:
        """Stop an idle member's process, or with ``kind="interrupt"`` end the agent's
        running turn. Stop isn't sticky: the next tag starts it again."""
        from omnigent.server.startup_inputs import StartupInputContext

        startup = getattr(app.state, "startup_inputs", None)
        dispatch = getattr(startup, "dispatch", None)
        if dispatch is None or agent.session_id is None or agent.added_by is None:
            return
        context = StartupInputContext(app, Headers({}), agent.added_by, uuid4().hex)
        try:
            await dispatch(context, agent.session_id, SessionEventInput(type=kind))
        except Exception:
            _logger.info("could not stop idle room agent %s", agent.session_id, exc_info=True)

    async def shutdown(self) -> None:
        for handle in self._idle.values():
            handle.cancel()
        self._idle.clear()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


def _step_name(turn: Turn, agents: dict[str, RoomAgent]) -> str:
    if turn.kind == "agent" and turn.target in agents:
        return f"{agents[turn.target].name}'s turn"
    if turn.kind == "zof":
        if not wants_check(turn):
            return "Zof's reply"
        return "Zof's retest" if _RETEST.search(turn.text) else "Zof's check"
    return f"the message to {turn.target}"


def skipped_notice(rest: list[Turn], agents: dict[str, RoomAgent], reason: str) -> str:
    """Say which later steps of a message didn't run, and why."""
    names = list(dict.fromkeys(_step_name(turn, agents) for turn in rest))
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"{listed[0].upper()}{listed[1:]} didn't run because {reason}."


def _ledger_sentence(check: Any) -> str:
    charges = getattr(check, "ledger_charges", None)
    if charges == 1:
        return "One debit for one payment after the retry."
    if isinstance(charges, int) and charges > 1:
        return f"The retry charged the customer {charges} times for one payment."
    return ""


def _verification_configured() -> bool:
    from omnigent.server import zof_verification

    return zof_verification.verification_configured()
