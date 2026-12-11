"""Routing, ordering and context for several coding agents and people in one room."""

import asyncio
from types import SimpleNamespace
from typing import cast

import pytest

from omnigent.entities.conversation import MessageData
from omnigent.errors import ErrorCode, OmnigentError
from omnigent.inner.native_attachments import FRAMEWORK_NOTICE_BLOCK_TYPE
from omnigent.server.neutral_rooms import (
    MEMBER_KEY_LABEL,
    MEMBER_ROOM_LABEL,
    ROOM_TURN_ORIGIN,
    RoomAgent,
    RoomService,
    Turn,
    _held_context,
    encode_member,
    member_label,
    next_key,
    plan_turns,
    room_members,
    split_turns,
    take_room_context,
    typed_message,
    unseen_context,
)
from omnigent.server.schemas import SessionEventInput
from omnigent.server.zof_speaker import absent_agent_notice
from omnigent.stores.conversation_store import STARTUP_LABEL
from omnigent.stores.conversation_store.sqlalchemy_store import SqlAlchemyConversationStore
from omnigent.stores.file_store import FileStore

CODEX = RoomAgent("codex", "codex-native", "leila", "room", default=True)
CLAUDE = RoomAgent("claude", "claude-native", "theo", None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # The film's ordered turn: Claude Code first, then Zof.
        (
            "@Claude Code, reuse the payment ID. @Zof, retest.",
            [
                Turn("agent", "claude", "@Claude Code, reuse the payment ID."),
                Turn("zof", "zof", "@Zof, retest."),
            ],
        ),
        (
            "@Claude Code, add payment retries",
            [Turn("agent", "claude", "@Claude Code, add payment retries")],
        ),
        ("@claude-code hi", [Turn("agent", "claude", "@claude-code hi")]),
        ("@claudecode hi", [Turn("agent", "claude", "@claudecode hi")]),
        # Zof asked to test a room with members checks the combined change.
        (
            "@Zof, drop the first bank reply. Do we charge twice?",
            [Turn("zof", "zof", "@Zof, drop the first bank reply. Do we charge twice?")],
        ),
        (
            "@Codex, review it.\n@Claude Code, fix what Codex finds.",
            [
                Turn("agent", "codex", "@Codex, review it."),
                Turn("agent", "claude", "@Claude Code, fix what Codex finds."),
            ],
        ),
        # A mid-sentence tag is plain text.
        (
            "@Claude Code, ask @Codex later. Thanks",
            [Turn("agent", "claude", "@Claude Code, ask @Codex later. Thanks")],
        ),
        # A tag for a known agent that isn't in the room is its own turn.
        (
            "@Claude Code, go. @Cursor, help.",
            [
                Turn("agent", "claude", "@Claude Code, go."),
                Turn("absent", "Cursor", "@Cursor, help."),
            ],
        ),
    ],
)
def test_plan_turns_routes_tags_in_order(text, expected):
    assert plan_turns(text, CODEX, [CLAUDE]) == expected


@pytest.mark.parametrize(
    "text",
    [
        "no tag at all",
        "hello @Claude Code",
        # The default agent alone keeps today's path.
        "@Codex, wire up the checkout receipt.",
        # A lone advisory Zof question keeps the #45 path.
        "@Zof what changed?",
        # A lone tag for an agent that isn't here keeps #51's path.
        "@Cursor do it",
        "@someone else",
    ],
)
def test_plan_turns_leaves_todays_paths_alone(text):
    assert plan_turns(text, CODEX, [CLAUDE]) is None


def test_zof_check_without_members_keeps_the_advisory_path():
    assert plan_turns("@Zof, retest.", CODEX, []) is None


def test_split_turns_needs_a_leading_tag():
    assert split_turns("Thanks. @Codex, go.", [CODEX]) == []


def test_members_round_trip_through_labels_in_added_order():
    later = RoomAgent("claude-2", "claude-native", "theo", "s2", added_at=20)
    earlier = RoomAgent("claude", "claude-native", "leila", None, added_at=10)
    labels = {
        member_label(later.key): encode_member(later),
        member_label(earlier.key): encode_member(earlier),
        "neutral.agent.bad": "{not json",
        "other": "x",
    }
    assert room_members(labels) == [earlier, later]
    assert [agent.name for agent in room_members(labels)] == ["Claude Code", "Claude Code 2"]
    assert all(len(encode_member(agent)) <= 256 for agent in (earlier, later))


def test_next_key_avoids_the_default_and_existing_members():
    assert next_key("codex-native", set()) == "codex"
    assert next_key("codex-native", {"codex"}) == "codex-2"
    assert next_key("codex-native", {"codex", "codex-2"}) == "codex-3"


def test_absent_agent_notice_points_to_the_agent_list():
    notice = absent_agent_notice("Cursor")
    assert "add it to this room from the agent list" in notice
    assert "Fork" not in notice


@pytest.fixture
def store(tmp_path):
    return SqlAlchemyConversationStore(f"sqlite:///{tmp_path / 'rooms.db'}")


def _say(store, room, role, text, *, by=None, agent=None, response="resp_1"):
    data = {
        "role": role,
        "content": [
            {"type": "output_text" if role == "assistant" else "input_text", "text": text}
        ],
    }
    if agent:
        data["agent"] = agent
    from omnigent.server.routes._sessions.helpers import _build_new_item

    item = _build_new_item(SessionEventInput(type="message", data=data), response, created_by=by)
    return store.append(room, [item])[0]


def test_unseen_context_lists_only_what_the_agent_has_not_seen(store):
    room = store.create_conversation(title="Payment retries").id
    _say(store, room, "user", "@Codex, wire up the checkout receipt.", by="theo")
    seen = _say(store, room, "assistant", "Receipt change is ready.", agent="codex-native-ui")
    store.set_labels(room, {"neutral.seen.claude": seen.id})
    _say(store, room, "user", "@Zof, do we charge twice?", by="imani")
    _say(
        store,
        room,
        "assistant",
        "One authorization. Two posted debits.",
        agent="zof",
        response="zof_speaker_" + "a" * 32,
    )

    context, newest = unseen_context(store, None, room, "claude")

    assert context is not None
    assert "Receipt change is ready." not in context
    assert "imani: @Zof, do we charge twice?" in context
    assert "Zof: One authorization. Two posted debits." in context
    assert newest is not None


def test_room_context_joins_a_member_message_only_on_delivery(store):
    room = store.create_conversation(title="Payment retries").id
    _say(store, room, "assistant", "Receipt change is ready.", agent="codex-native-ui")
    member = store.create_conversation(title="Claude Code in Payment retries")
    store.set_labels(member.id, {MEMBER_ROOM_LABEL: room, MEMBER_KEY_LABEL: "claude"})
    listed = RoomAgent("claude", "claude-native", "theo", member.id)
    store.set_labels(room, {member_label("claude"): encode_member(listed)})
    member = store.get_conversation(member.id)
    text = [{"type": "input_text", "text": "Add retries."}]
    body = SessionEventInput(type="message", data={"role": "user", "content": text})

    sent = asyncio.run(RoomService(store, None).with_room_context(member, body))

    # What the person wrote is saved untouched; the context waits for the forward.
    assert sent.data["content"] == text
    stable_id = sent.data["stable_id"]
    block = take_room_context(member.id, stable_id)
    assert block is not None and block["type"] == FRAMEWORK_NOTICE_BLOCK_TYPE
    metadata = block["source_metadata"]
    assert isinstance(metadata, dict)
    assert "Codex: Receipt change is ready." in metadata["room_context"]
    assert take_room_context(member.id, stable_id) is None
    again = asyncio.run(RoomService(store, None).with_room_context(member, body))
    assert again is body


def test_a_room_without_members_gets_no_context(store):
    room = store.create_conversation(title="Solo").id
    _say(store, room, "user", "hi", by="leila")
    conv = store.get_conversation(room)
    body = SessionEventInput(
        type="message", data={"role": "user", "content": [{"type": "input_text", "text": "x"}]}
    )
    assert asyncio.run(RoomService(store, None).with_room_context(conv, body)) is body


class _Recorder(RoomService):
    def __init__(self, store):
        super().__init__(store, None)
        self.events: list[str] = []
        self.release = asyncio.Event()

    async def agent_turn(self, app, room, agent, text, actor, files=None):
        self.events.append(f"start {agent.key}")
        await self.release.wait()
        self.events.append(f"end {agent.key}")

    async def combined_check(self, app, room, agents):
        self.events.append("zof check " + ",".join(sorted(a.key for a in agents)))

    async def post_zof(self, room, text):  # type: ignore[override]
        self.events.append("zof: " + text)
        return SimpleNamespace(id="x")


def test_turns_run_in_order_and_zof_waits_for_the_agent(store):
    room = store.create_conversation(title="Payment retries").id
    service = _Recorder(store)
    claude = RoomAgent("claude", "claude-native", "theo", "member")
    turns = plan_turns(
        "@Claude Code, reuse the payment ID. @Zof, retest. @Cursor, look.", CODEX, [claude]
    )
    assert turns is not None

    async def scenario():
        run = asyncio.create_task(service._run(None, room, turns, "leila", "src", CODEX, [claude]))
        while not service.events:
            await asyncio.sleep(0)
        await asyncio.sleep(0.01)  # custom-lint: disable=sleep-then-assert -- proves Zof waits
        assert service.events == ["start claude"]
        service.release.set()
        await run

    asyncio.run(scenario())
    assert service.events[:3] == ["start claude", "end claude", "zof check claude,codex"]
    assert service.events[3] == "zof: " + absent_agent_notice("Cursor")


def test_turns_stop_when_the_sender_loses_access(store, monkeypatch):
    room = store.create_conversation(title="Payment retries").id
    service = _Recorder(store)
    monkeypatch.setattr(service, "_still_allowed", lambda actor, room: False)
    turns = [Turn("zof", "zof", "@Zof, retest.")]
    asyncio.run(service._run(None, room, turns, "leila", "src", CODEX, []))
    assert service.events == []


class _CheckRoom(RoomService):
    def __init__(self, store, runner, check_states):
        self.states = list(check_states)

        async def start(room, room_id, source, repo, *, start):
            status = self.states.pop(0)
            return SimpleNamespace(
                status=status, ledger_charges=1 if status == "passed" else 2, reason=None
            )

        super().__init__(store, None, start_posted_check=start)
        self.runner = runner
        self.calls: list[tuple[str, str, dict]] = []

    async def _runner_call(self, session, step, payload):
        self.calls.append((session, step, payload))
        return self.runner(session, step, payload)


def _room_texts(store, room):
    return [
        item.data.content[0]["text"]
        for item in store.list_items(room, order="asc", type="message").data
        if isinstance(item.data, MessageData)
    ]


def _bind(monkeypatch, repo="example/payments-demo"):
    from omnigent.server import zof_room_binding

    async def binding(room_id, lookup=None, *, fresh=False):
        return zof_room_binding.Bound(repo, None) if repo else zof_room_binding.Unbound()

    monkeypatch.setattr("omnigent.server.zof_verification.verification_configured", lambda: True)
    monkeypatch.setattr(zof_room_binding, "room_binding", binding)


def test_combined_check_merges_every_agent_and_verifies_that_commit(store, monkeypatch):
    _bind(monkeypatch)
    monkeypatch.setattr("omnigent.server.neutral_rooms._CHECK_POLL_S", 0)
    room = store.create_conversation(title="Payment retries").id
    combined = "c" * 40

    def runner(session, step, payload):
        if step == "snapshot":
            return {
                "commit": ("a" if session == room else "b") * 40,
                "head": "0" * 40,
                "base": "0" * 40,
            }
        assert step == "combine"
        assert payload["commits"] == ["a" * 40, "b" * 40]
        assert payload["branch"] == f"neutral/{room}/combined"
        return {"commit": combined, "conflicts": [], "pushed": True}

    service = _CheckRoom(store, runner, ["running", "passed"])
    default = RoomAgent("codex", "codex-native", "leila", room, default=True)
    member = RoomAgent("claude", "claude-native", "theo", "member-session")
    asyncio.run(service.combined_check(None, room, [default, member]))

    texts = _room_texts(store, room)
    assert texts[0] == (
        "Testing the combined change from Codex and Claude Code.\n\n"
        f"https://github.com/example/payments-demo/commit/{combined}"
    )
    assert texts[1] == "Retest passed. One debit for one payment after the retry."


def test_combined_check_reports_a_conflict_without_verifying(store, monkeypatch):
    _bind(monkeypatch)
    room = store.create_conversation(title="Payment retries").id

    def runner(session, step, payload):
        if step == "snapshot":
            return {"commit": ("a" if session == room else "b") * 40, "head": "0" * 40}
        return {"commit": None, "conflicts": ["payments/retry.py"], "pushed": False}

    service = _CheckRoom(store, runner, [])
    default = RoomAgent("codex", "codex-native", "leila", room, default=True)
    member = RoomAgent("claude", "claude-native", "theo", "member-session")
    asyncio.run(service.combined_check(None, room, [default, member]))
    assert _room_texts(store, room) == [
        "The changes from Codex and Claude Code conflict in payments/retry.py, "
        "so they can't be tested together yet."
    ]


def test_mirrored_reply_keeps_the_agent_byline_and_skips_commentary(store):
    room = store.create_conversation(title="Payment retries").id
    member = store.create_conversation(title="Claude").id
    commentary = _say(
        store, member, "assistant", "Let me look at retry.py", agent="claude-native-ui"
    )
    final = _say(
        store, member, "assistant", "Retry patch is up for review.", agent="claude-native-ui"
    )
    service = RoomService(store, None)
    agent = RoomAgent("claude", "claude-native", "theo", member)
    asyncio.run(service._mirror_reply(room, agent, [commentary, final]))
    (item,) = store.list_items(room, type="message").data
    api = item.to_api_dict()
    assert api["model"] == "claude-native-ui"
    assert (
        api["response_id"].startswith("room_agent_")
        and len(api["response_id"]) == len("room_agent_") + 32
    )
    assert api["content"][0]["text"] == "Retry patch is up for review."


def test_changes_chip_is_posted_under_the_reply(store):
    room = store.create_conversation(title="Payment retries").id
    member = store.create_conversation(title="Claude").id
    files = [
        {
            "path": "payments/retry.py",
            "status": "modified",
            "added": 2,
            "removed": 0,
            "patch": "@@\n+x",
            "truncated": False,
        }
    ]

    def runner(session, step, payload):
        if step == "snapshot":
            return {"commit": "b" * 40, "head": "a" * 40, "base": "a" * 40}
        assert payload == {"from": "a" * 40, "to": "b" * 40}
        return {"files": files}

    service = _CheckRoom(store, runner, [])
    agent = RoomAgent("claude", "claude-native", "theo", member)
    asyncio.run(service._mirror_reply(room, agent, []))
    asyncio.run(service._post_changes(room, agent))
    reply, chip = store.list_items(room, order="asc").data
    view = chip.to_api_dict()
    assert view["type"] == "resource_event"
    assert view["event_type"] == "neutral.room_agent.changes"
    assert view["resource_id"] == reply.id and view["response_id"] == reply.response_id
    assert view["resource"] == {"agent_key": "claude", "agent_name": "Claude Code", "files": files}
    # The next turn diffs from this snapshot, so an unchanged tree posts nothing.
    asyncio.run(service._post_changes(room, agent))
    assert len(store.list_items(room).data) == 2


def test_reserved_room_agent_prefix_is_rejected():
    from omnigent.errors import OmnigentError
    from omnigent.zof import reject_direct_response_id

    with pytest.raises(OmnigentError):
        reject_direct_response_id("room_agent_" + "0" * 32)
    reject_direct_response_id("resp_ordinary")


def test_combined_check_names_a_room_with_no_repository(store, monkeypatch):
    from omnigent.server.zof_room_binding import NO_REPOSITORY

    _bind(monkeypatch, repo=None)
    room = store.create_conversation(title="Payment retries").id

    def runner(session, step, payload):
        if step == "snapshot":
            return {"commit": ("a" if session == room else "b") * 40, "head": "0" * 40}
        return {"commit": "c" * 40, "conflicts": [], "pushed": True}

    service = _CheckRoom(store, runner, [])
    default = RoomAgent("codex", "codex-native", "leila", room, default=True)
    member = RoomAgent("claude", "claude-native", "theo", "member-session")
    asyncio.run(service.combined_check(None, room, [default, member]))
    assert _room_texts(store, room) == [
        f"Combined the changes from Codex and Claude Code as {'c' * 12}. {NO_REPOSITORY}"
    ]


def test_a_room_without_members_keeps_todays_path_for_several_tags():
    assert plan_turns("@Claude Code, fix it. @Zof, retest.", CODEX, []) is None


def test_clients_cannot_write_room_labels():
    from omnigent.errors import OmnigentError
    from omnigent.server.routes._sessions.helpers import _reject_server_reserved_label_seed

    for label in (MEMBER_ROOM_LABEL, MEMBER_KEY_LABEL, member_label("x"), "neutral.seen.x"):
        with pytest.raises(OmnigentError):
            _reject_server_reserved_label_seed({label: "v"})
        with pytest.raises(OmnigentError):
            _reject_server_reserved_label_seed({label: "v"}, at_creation=True)


def test_a_forged_member_entry_never_reaches_someone_elses_session(store):
    room = store.create_conversation(title="Payment retries").id
    victim = store.create_conversation(title="Private work").id
    forged = RoomAgent("x", "codex-native", "attacker", victim)
    service = _Recorder(store)
    # The victim's session doesn't point back to this room.
    assert asyncio.run(service._genuine(room, forged)) is False
    store.set_labels(victim, {MEMBER_ROOM_LABEL: room, MEMBER_KEY_LABEL: "x"})
    assert asyncio.run(service._genuine(room, forged)) is True  # no permission store here
    # A session that claims a room which doesn't list it gets no context.
    stranger = store.create_conversation(title="Mine")
    store.set_labels(stranger.id, {MEMBER_ROOM_LABEL: room, MEMBER_KEY_LABEL: "claude"})
    _say(store, room, "user", "secret plan", by="leila")
    body = SessionEventInput(
        type="message", data={"role": "user", "content": [{"type": "input_text", "text": "hi"}]}
    )
    conv = store.get_conversation(stranger.id)
    sent = asyncio.run(RoomService(store, None).with_room_context(conv, body))
    assert sent is body


def test_room_events_are_valid_stream_events():
    from pydantic import TypeAdapter

    from omnigent.runtime import session_stream
    from omnigent.server.neutral_rooms import _publish_agent_status, publish_members_changed
    from omnigent.server.schemas import ServerStreamEvent

    sent = []
    adapter = TypeAdapter(ServerStreamEvent)
    original = session_stream.publish
    session_stream.publish = lambda room, event: sent.append(event) or 1  # type: ignore[assignment]
    try:
        _publish_agent_status("room", CODEX, "working")
        publish_members_changed("room")
    finally:
        session_stream.publish = original
    assert [adapter.validate_python(event).type for event in sent] == [
        "room.agent_status",
        "room.members_changed",
    ]


class _Startup:
    ready = True

    async def enqueue(self, session, event, **kwargs):
        return SimpleNamespace(id="sent")

    async def deliver_pending(self, app, session):
        return self.ready


class _TurnRoom(_CheckRoom):
    """A room whose agent turns end at once; *during* runs while the agent works."""

    def __init__(self, store, runner, during=None):
        super().__init__(store, runner, [])
        self.during = during or (lambda session: None)
        self.checks = 0

    async def _wait_turn(self, session, cursor, sent=None):
        self.during(session)
        return []

    async def combined_check(self, app, room, agents):
        self.checks += 1


def _snapshots(*commits, files=()):
    """A runner whose tree is *commits* in turn, on top of an older HEAD."""
    queue = list(commits)

    def runner(session, step, payload):
        if step == "snapshot":
            return {"commit": queue.pop(0) if len(queue) > 1 else queue[0], "head": "0" * 40}
        return {"files": list(files)}

    return runner


def test_a_turn_that_changes_nothing_posts_no_chip_over_older_edits(store, monkeypatch):
    # The tree already differs from HEAD before the turn (an earlier edit nobody
    # committed). "@Codex hi" changes nothing, so no chip may show that old edit.
    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: _Startup())
    room = store.create_conversation(title="Payment retries").id
    old_edit = "c" * 40
    service = _TurnRoom(store, _snapshots(old_edit, old_edit, files=[{"path": "fixture.py"}]))
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    assert asyncio.run(service.agent_turn(None, room, codex, "@Codex hi", "leila")) is None
    assert [step for _, step, _ in service.calls] == ["snapshot", "snapshot"]
    assert [item.type for item in store.list_items(room).data] == []


class _Delivers(_Startup):
    """Delivers like a native agent: the held context joins on the way, the text echoes back."""

    def __init__(self, service, store, *, lose=False, fail=False):
        self.service, self.store = service, store
        self.lose, self.fail = lose, fail
        self.event = None
        self.notices: list[str | None] = []

    async def enqueue(self, session, event, **kwargs):
        self.event = event
        if self.fail:
            raise OmnigentError("The input couldn't be saved.", code=ErrorCode.CONFLICT)
        return SimpleNamespace(id="sent")

    async def deliver_pending(self, app, session):
        from omnigent.server.routes._sessions.helpers import _build_new_item

        if self.lose:
            # As after a restart, or on a replica that never held it.
            _held_context.clear()
        conv = self.store.get_conversation(session)
        body = await self.service.with_room_context(conv, self.event)
        block = take_room_context(session, body.data["stable_id"])
        self.notices.append(block and block["source_metadata"]["room_context"])
        echo = {key: body.data[key] for key in ("role", "content", "origin")}
        item = _build_new_item(SessionEventInput(type="message", data=echo), "resp_turn")
        self.store.append(session, [item])
        return True


def test_a_turn_notice_reaches_only_the_agent(store, monkeypatch):
    room = store.create_conversation(title="Payment retries").id
    service = _TurnRoom(store, _snapshots("a" * 40))
    startup = _Delivers(service, store)
    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: startup)
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    for notice in ("Free Flow. Goal: add retries.", "Your turn in Free Flow."):
        turn = service.agent_turn(None, room, codex, "Codex's turn.", "leila", notice=notice)
        assert asyncio.run(turn) is None
        assert startup.notices[-1] == notice
    # The room shows the short line, marked as the room's; the notices never land.
    assert _room_texts(store, room) == ["Codex's turn.", "Codex's turn."]
    assert {item.data.origin for item in store.list_items(room).data} == {ROOM_TURN_ORIGIN}
    # Other agents aren't told about the room's own turn lines either.
    assert unseen_context(store, None, room, "claude")[0] is None


def test_a_lost_notice_still_delivers_the_turn_text(store, monkeypatch):
    room = store.create_conversation(title="Payment retries").id
    service = _TurnRoom(store, _snapshots("a" * 40))
    startup = _Delivers(service, store, lose=True)
    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: startup)
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    turn = service.agent_turn(
        None, room, codex, "Codex's turn. End with a status.", "leila", notice="b"
    )
    assert asyncio.run(turn) is None
    assert startup.notices == [None]
    assert _room_texts(store, room) == ["Codex's turn. End with a status."]


def test_a_turn_that_cannot_be_saved_holds_no_notice(store, monkeypatch):
    room = store.create_conversation(title="Payment retries").id
    service = _TurnRoom(store, _snapshots("a" * 40))
    startup = _Delivers(service, store, fail=True)
    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: startup)
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    with pytest.raises(OmnigentError):
        asyncio.run(
            service.agent_turn(None, room, codex, "Codex's turn.", "leila", notice="brief")
        )
    assert take_room_context(room, startup.event.data["stable_id"]) is None


def test_a_members_turn_notice_joins_its_room_context(store, monkeypatch):
    room = store.create_conversation(title="Payment retries").id
    _say(store, room, "assistant", "x" * 9000, agent="codex-native-ui")
    _say(store, room, "assistant", "Receipt change is ready.", agent="codex-native-ui")
    member = store.create_conversation(title="Claude Code in Payment retries").id
    store.set_labels(member, {MEMBER_ROOM_LABEL: room, MEMBER_KEY_LABEL: "claude"})
    claude = RoomAgent("claude", "claude-native", "theo", member)
    store.set_labels(room, {member_label("claude"): encode_member(claude)})
    service = _TurnRoom(store, _snapshots("a" * 40))
    startup = _Delivers(service, store)
    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: startup)
    brief = "Free Flow. Goal: add retries."
    assert (
        asyncio.run(service.agent_turn(None, room, claude, "Your turn.", "theo", notice=brief))
        is None
    )
    (notice,) = startup.notices
    # The brief comes whole, then the room's newest messages, all within the notice's limit.
    assert notice.startswith(brief + "\n\n")
    assert notice.endswith("Codex: Receipt change is ready.")
    assert len(notice) <= 8000
    assert brief not in "".join(_room_texts(store, room))


def test_a_chip_shows_only_what_the_turn_changed(store, monkeypatch):
    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: _Startup())
    room = store.create_conversation(title="Payment retries").id
    files = [{"path": "README.md", "status": "modified", "added": 1, "removed": 0}]
    service = _TurnRoom(store, _snapshots("c" * 40, "d" * 40, files=files))
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    asyncio.run(service.agent_turn(None, room, codex, "@Codex, add a line", "leila"))
    (diff,) = [payload for _, step, payload in service.calls if step == "diff"]
    assert diff == {"from": "c" * 40, "to": "d" * 40}
    (chip,) = store.list_items(room).data
    assert chip.to_api_dict()["resource"]["files"] == files


def test_a_failed_turn_says_the_later_steps_did_not_run(store, monkeypatch):
    from omnigent.server.routes._sessions.common import _LAST_TASK_ERROR_AT_LABEL_KEY

    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: _Startup())
    room = store.create_conversation(title="Payment retries").id
    member = store.create_conversation(title="Claude").id
    store.set_labels(member, {MEMBER_ROOM_LABEL: room, MEMBER_KEY_LABEL: "claude"})
    # An error from an earlier turn must not count against this one.
    store.set_labels(member, {_LAST_TASK_ERROR_AT_LABEL_KEY: "1"})

    def fail(session):
        store.set_labels(session, {_LAST_TASK_ERROR_AT_LABEL_KEY: "2"})

    service = _TurnRoom(store, _snapshots("a" * 40), during=fail)
    claude = RoomAgent("claude", "claude-native", "theo", member)
    turns = plan_turns(
        "@Claude Code, add a README line. @Zof, retest. @Codex, review it.", CODEX, [claude]
    )
    assert turns is not None
    asyncio.run(service._run(None, room, turns, "leila", "src", CODEX, [claude]))
    assert service.checks == 0
    assert _room_texts(store, room)[-1] == (
        "Zof's retest and Codex's turn didn't run because Claude Code's turn failed."
    )


def test_a_turn_that_succeeds_after_an_old_failure_lets_zof_check(store, monkeypatch):
    from omnigent.server.routes._sessions.common import _LAST_TASK_ERROR_AT_LABEL_KEY

    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: _Startup())
    room = store.create_conversation(title="Payment retries").id
    member = store.create_conversation(title="Claude").id
    store.set_labels(member, {MEMBER_ROOM_LABEL: room, MEMBER_KEY_LABEL: "claude"})
    store.set_labels(member, {_LAST_TASK_ERROR_AT_LABEL_KEY: "1"})
    service = _TurnRoom(store, _snapshots("a" * 40))
    claude = RoomAgent("claude", "claude-native", "theo", member)
    turns = plan_turns("@Claude Code, add a README line. @Zof, retest.", CODEX, [claude])
    assert turns is not None
    asyncio.run(service._run(None, room, turns, "leila", "src", CODEX, [claude]))
    assert service.checks == 1


def test_a_plain_message_to_the_default_agent_chips_only_its_own_changes(store):
    # "@Codex hi" in a room with members goes to the room's own runner, and the
    # server watches that turn. An older uncommitted edit must not become its chip.
    room = store.create_conversation(title="Payment retries").id
    store.set_labels(
        room,
        {"omnigent.wrapper": "codex-native-ui", member_label("claude"): encode_member(CLAUDE)},
    )
    conv = store.get_conversation(room)
    assert conv is not None
    old_edit = "c" * 40
    service = _TurnRoom(store, _snapshots(old_edit, old_edit, files=[{"path": "fixture.py"}]))

    async def scenario():
        await service.watch_default_turn(conv)
        await asyncio.gather(*service._tasks)

    asyncio.run(scenario())
    assert [step for _, step, _ in service.calls] == ["snapshot", "snapshot"]
    assert store.list_items(room).data == []


def test_an_agent_that_never_starts_names_the_skipped_steps(store, monkeypatch):
    from omnigent.server.startup_inputs import ManagedStartupInputs

    class _Offline(ManagedStartupInputs):
        async def deliver_pending(self, app, session):
            return False

    startup = _Offline(store, None)
    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: startup)
    monkeypatch.setattr("omnigent.server.neutral_rooms._LAUNCH_TIMEOUT_S", 0)
    room = store.create_conversation(title="Payment retries").id
    member = store.create_conversation(title="Claude").id
    store.set_labels(member, {MEMBER_ROOM_LABEL: room, MEMBER_KEY_LABEL: "claude"})
    service = _TurnRoom(store, _snapshots("a" * 40))
    claude = RoomAgent("claude", "claude-native", "theo", member)
    turns = plan_turns("@Claude Code, add a README line. @Zof, retest.", CODEX, [claude])
    assert turns is not None
    asyncio.run(service._run(None, room, turns, "leila", "src", CODEX, [claude]))
    assert service.checks == 0
    assert _room_texts(store, room) == [
        "Claude Code didn't start. Check that its computer is online.",
        "Zof's retest didn't run because Claude Code didn't start.",
    ]
    # The saved turn is withdrawn, so a runner that comes back later doesn't get it.
    assert store.list_pending_inputs(member) == []


async def _runner_gone(*args, **kwargs):
    return None


def _restarted_host(store, monkeypatch, *, host_online, refusal=None):
    """A room on a host that came back without its runner, as after a restart."""

    class _NoRunner(_Startup):
        ready = False

    startup = _NoRunner()
    launches = []

    async def launch(conv, conversation_store, host_registry, host_conn):
        launches.append((conv.id, conv.runner_id, host_conn))
        startup.ready = True
        return SimpleNamespace(runner_id="runner_new", error=refusal, error_code=None)

    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: startup)
    monkeypatch.setattr(
        "omnigent.server.routes.sessions._wait_for_host_bound_runner_client", _runner_gone
    )
    monkeypatch.setattr("omnigent.server.routes.sessions._launch_runner_on_host", launch)
    host = SimpleNamespace(host_id="a" * 32)
    room = store.create_conversation(
        title="Payment retries", host_id=host.host_id, workspace="/repo", runner_id="runner_old"
    ).id
    store.touch_runner_liveness(["runner_old"], now=1796998877)
    registry = SimpleNamespace(get=lambda host_id: host if host_online else None)
    app = SimpleNamespace(state=SimpleNamespace(host_registry=registry))
    return app, room, host, launches


def test_a_turn_relaunches_a_runner_gone_from_an_online_host(store, monkeypatch):
    app, room, host, launches = _restarted_host(store, monkeypatch, host_online=True)
    monkeypatch.setattr("omnigent.server.neutral_rooms._LAUNCH_TIMEOUT_S", 2)
    service = _TurnRoom(store, _snapshots("a" * 40))
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    assert asyncio.run(service.agent_turn(app, room, codex, "@Codex hi", "leila")) is None
    assert launches == [(room, "runner_old", host)]
    assert _room_texts(store, room) == []


def test_a_refused_relaunch_ends_the_turn_without_the_hosts_text(store, monkeypatch):
    refusal = "harness 'codex' is not configured on host 'laptop'"
    app, room, _, launches = _restarted_host(store, monkeypatch, host_online=True, refusal=refusal)
    monkeypatch.setattr("omnigent.server.neutral_rooms._LAUNCH_TIMEOUT_S", 2)
    service = _TurnRoom(store, _snapshots("a" * 40))
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    assert asyncio.run(service.agent_turn(app, room, codex, "hi", "leila")) == (
        "Codex didn't start"
    )
    assert len(launches) == 1
    assert _room_texts(store, room) == ["Codex didn't start: its computer refused to start it."]


def test_a_turn_on_an_offline_host_still_says_it_did_not_start(store, monkeypatch):
    app, room, _, launches = _restarted_host(store, monkeypatch, host_online=False)
    monkeypatch.setattr("omnigent.server.neutral_rooms._LAUNCH_TIMEOUT_S", 0)
    service = _TurnRoom(store, _snapshots("a" * 40))
    codex = RoomAgent("codex", "codex-native", "leila", room, default=True)
    assert asyncio.run(service.agent_turn(app, room, codex, "hi", "leila")) == (
        "Codex didn't start"
    )
    assert launches == []
    assert _room_texts(store, room) == ["Codex didn't start. Check that its computer is online."]


def test_ready_harnesses_lists_agents_ready_on_the_actors_live_host(store):
    import time

    from omnigent.stores.host_store import Host

    now = int(time.time())

    def host(host_id, user, status, harnesses):
        return Host(host_id, host_id, user, status, now, now, configured_harnesses=harnesses)

    ready = {"claude-native": True, "codex-native": "needs-auth", "pi": True}
    hosts = SimpleNamespace(
        get_host=lambda host_id: None,
        list_hosts=lambda user: [
            host("off", user, "offline", {"codex-native": True}),
            host("on", user, "online", ready),
        ],
    )
    app = SimpleNamespace(state=SimpleNamespace(host_store=hosts))
    conv = store.create_conversation(title="Room")
    service = RoomService(store, None)
    assert service.ready_harnesses(app, conv, "theo") == ["claude-native"]
    assert service.ready_harnesses(SimpleNamespace(state=SimpleNamespace()), conv, "theo") == []


def test_on_room_host_needs_the_actor_on_the_rooms_live_computer(store):
    import dataclasses
    import time

    from omnigent.stores.host_store import Host

    now = int(time.time())
    room_host = Host("room", "room", "theo", "online", now, now)
    own_host = Host("laptop", "laptop", "leila", "online", now, now)
    hosts = SimpleNamespace(
        get_host=lambda host_id: room_host if host_id == "room" else None,
        list_hosts=lambda user: [h for h in (room_host, own_host) if h.user_id == user],
    )
    app = SimpleNamespace(state=SimpleNamespace(host_store=hosts))
    conv = dataclasses.replace(store.create_conversation(title="Room"), host_id="room")
    service = RoomService(store, None)
    assert service.on_room_host(app, conv, "theo")
    # Leila's agents would run on her laptop, away from the room's change.
    assert not service.on_room_host(app, conv, "leila")
    room_host = dataclasses.replace(room_host, status="offline")
    assert not service.on_room_host(app, conv, "theo")


@pytest.mark.parametrize(
    ("last_seen", "startup", "tunnel", "launches"),
    [
        (1796998877, {}, None, True),  # stopped idle
        # Its host restarted: the tunnel's clean close cleared its last-seen stamp.
        (None, {}, None, True),
        (None, {STARTUP_LABEL: "pending"}, None, False),  # still starting
        (1796998877, {}, object(), False),  # its runner is up
    ],
)
def test_a_stopped_member_is_relaunched_on_its_host(
    store, monkeypatch, last_seen, startup, tunnel, launches
):
    from omnigent.server.routes._sessions import helpers

    conv = SimpleNamespace(
        archived=False,
        host_id="host",
        runner_id="runner_old",
        runner_last_seen=last_seen,
        workspace="/repo",
        labels=startup,
    )
    monkeypatch.setattr(store, "get_conversation", lambda *args, **kwargs: conv)
    launched = []

    async def launch(conv, conversation_store, hosts, connection):
        launched.append(conv.runner_id)
        return SimpleNamespace(runner_id="runner_new", error_code=None, error=None)

    monkeypatch.setattr(helpers, "_launch_runner_on_host", launch)
    monkeypatch.setattr(
        "omnigent.server.routes.sessions._wait_for_host_bound_runner_client", _runner_gone
    )
    app = SimpleNamespace(
        state=SimpleNamespace(
            host_registry={"host": object()},
            tunnel_registry={"runner_old": tunnel} if tunnel else {},
        )
    )
    assert asyncio.run(RoomService(store, None)._wake(app, "member")) is launches
    assert launched == (["runner_old"] if launches else [])


def test_a_relaunch_the_host_refuses_says_why(store, monkeypatch):
    from omnigent.server.routes._sessions import helpers

    conv = SimpleNamespace(
        archived=False,
        host_id="host",
        runner_id="r",
        runner_last_seen=1,
        workspace="/repo",
        labels={},
    )
    monkeypatch.setattr(store, "get_conversation", lambda *args, **kwargs: conv)

    async def launch(conv, conversation_store, hosts, connection):
        return SimpleNamespace(
            runner_id="runner_new",
            error_code="harness_not_configured",
            error="Claude Code isn't set up.",
        )

    monkeypatch.setattr(helpers, "_launch_runner_on_host", launch)
    monkeypatch.setattr(
        "omnigent.server.routes.sessions._wait_for_host_bound_runner_client", _runner_gone
    )
    app = SimpleNamespace(
        state=SimpleNamespace(host_registry={"host": object()}, tunnel_registry={})
    )
    assert asyncio.run(RoomService(store, None)._wake(app, "m")) == "Claude Code isn't set up."


class _Files:
    """A file store holding one screenshot uploaded to *room*."""

    def __init__(self, room):
        self.rows = {
            ("shot", room): SimpleNamespace(
                id="shot",
                filename="failure.png",
                bytes=10,
                content_type="image/png",
                blob_key=None,
                source_metadata=None,
            )
        }

    def get(self, file_id, session_id=None):
        return self.rows.get((file_id, session_id))

    def create(self, *, session_id, file_id, **fields):
        self.rows[(file_id, session_id)] = SimpleNamespace(id=file_id, **fields)


def test_a_member_turn_gets_the_message_files_in_its_own_session(store, monkeypatch):
    sent = []

    class _Recording(_Startup):
        async def enqueue(self, session, event, **kwargs):
            sent.append((session, event.data["content"]))
            return SimpleNamespace(id="sent")

    monkeypatch.setattr("omnigent.server.startup_inputs.session_inputs", lambda app: _Recording())
    room = store.create_conversation(title="Payment retries").id
    member = store.create_conversation(title="Codex").id
    service = _TurnRoom(store, _snapshots("a" * 40))
    files = _Files(room)
    service.file_store = cast("FileStore", files)
    monkeypatch.setattr(service, "_genuine", lambda room, agent: _true())
    codex = RoomAgent("codex", "codex-native", "leila", member)
    shot = {"type": "input_image", "file_id": "shot", "filename": "failure.png"}

    async def scenario():
        for _ in range(2):
            await service.agent_turn(None, room, codex, "@Codex, why?", "leila", [shot])
        await service.shutdown()

    asyncio.run(scenario())
    (copy,) = [key for key in files.rows if key[1] == member]
    assert files.rows[copy].blob_key == "shot"  # the room's bytes, not a second upload
    # Sent twice, the turn reuses its copy.
    assert sent == [(member, [{**shot, "file_id": copy[0]}, _text("@Codex, why?")])] * 2


async def _true():
    return True


def _text(text):
    return {"type": "input_text", "text": text}


def test_typed_message_reads_the_text_and_its_uploads():
    shot = {"type": "input_image", "file_id": "shot"}
    assert typed_message([shot, _text("@Codex, why?")]) == ("@Codex, why?", [shot])
    assert typed_message([_text("a"), _text("b")]) is None
    assert typed_message([{"type": "input_image", "image_url": "data:"}, _text("a")]) is None


def _stopped_member(store, monkeypatch, room, hosts):
    """A member whose runner stopped (its host restarted); a relaunch reconnects it."""
    from omnigent.server.routes._sessions import helpers

    # As after a host restart: the runner's tunnel closed and cleared its stamp.
    stopped = SimpleNamespace(
        archived=False,
        host_id="host",
        runner_id="runner_old",
        runner_last_seen=None,
        workspace="/repo",
        labels={},
    )
    read = store.get_conversation
    monkeypatch.setattr(
        store,
        "get_conversation",
        lambda session, *a, **k: stopped if session == "member" else read(session, *a, **k),
    )
    tunnels: dict[str, object] = {}
    launched: list[str] = []

    async def launch(conv, conversation_store, hosts, connection):
        launched.append(conv.runner_id)
        tunnels["runner_old"] = object()
        return SimpleNamespace(runner_id="runner_old", error_code=None, error=None)

    monkeypatch.setattr(helpers, "_launch_runner_on_host", launch)
    monkeypatch.setattr(
        "omnigent.server.routes.sessions._wait_for_host_bound_runner_client", _runner_gone
    )

    def runner(session, step, payload):
        if step == "snapshot":
            if session == "member" and "runner_old" not in tunnels:
                return None
            return {"commit": ("a" if session == room else "b") * 40, "head": "0" * 40}
        return {"commit": "c" * 40, "conflicts": [], "pushed": True}

    app = SimpleNamespace(state=SimpleNamespace(host_registry=hosts, tunnel_registry=tunnels))
    return app, runner, launched


def test_zof_retest_wakes_a_stopped_member_once(store, monkeypatch):
    _bind(monkeypatch)
    monkeypatch.setattr("omnigent.server.neutral_rooms._CHECK_POLL_S", 0)
    room = store.create_conversation(title="Payment retries").id
    app, runner, launched = _stopped_member(store, monkeypatch, room, {"host": object()})
    service = _CheckRoom(store, runner, ["passed", "passed"])
    default = RoomAgent("claude", "claude-native", "leila", room, default=True)
    codex = RoomAgent("codex", "codex-native", "theo", "member")
    retest = [Turn("zof", "zof", "@Zof, retest.")]

    async def scenario():
        await service._run(app, room, retest, "leila", "src", default, [codex])
        await service._run(app, room, retest, "leila", "src", default, [codex])
        await service.shutdown()

    asyncio.run(scenario())
    texts = _room_texts(store, room)
    assert not [text for text in texts if "isn't connected" in text]
    assert texts[0].startswith("Testing the combined change from Claude Code and Codex.")
    assert launched == ["runner_old"]  # the second retest finds it running


def test_zof_retest_says_a_really_offline_host_isnt_connected(store, monkeypatch):
    _bind(monkeypatch)
    room = store.create_conversation(title="Payment retries").id
    app, runner, launched = _stopped_member(store, monkeypatch, room, {})
    service = _CheckRoom(store, runner, [])
    default = RoomAgent("claude", "claude-native", "leila", room, default=True)
    codex = RoomAgent("codex", "codex-native", "theo", "member")
    asyncio.run(
        service._run(
            app, room, [Turn("zof", "zof", "@Zof, retest.")], "leila", "src", default, [codex]
        )
    )
    assert launched == []
    assert _room_texts(store, room) == [
        "Couldn't read Codex's change: Codex's computer isn't connected."
    ]
