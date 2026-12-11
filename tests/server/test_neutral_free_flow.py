"""Free Flow: one goal, the room's agents take turns, then Zof checks the result."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from omnigent.server import neutral_free_flow as flow
from omnigent.server.neutral_free_flow import (
    FREE_FLOW_LABEL,
    MAX_TURNS,
    NEXT_TURN,
    free_flow_brief,
    free_flow_running,
    free_flow_state,
    next_speaker,
    reported_done,
    run_free_flow,
    stop_free_flow,
    turn_line,
)
from omnigent.server.neutral_rooms import RoomAgent, RoomService, encode_member, member_label
from omnigent.stores.conversation_store.sqlalchemy_store import SqlAlchemyConversationStore
from tests._helpers.polling import poll_until_async
from tests.server.test_neutral_rooms import _say


@pytest.fixture
def store(tmp_path):
    return SqlAlchemyConversationStore(f"sqlite:///{tmp_path / 'rooms.db'}")


CLAUDE = RoomAgent("claude", "claude-native", "theo", "s1", default=True)
CODEX = RoomAgent("codex", "codex-native", "leila", "s2")
AGENTS = [CLAUDE, CODEX]


class _Flow(RoomService):
    """Plays scripted replies instead of running real agents; ``None`` posts no reply."""

    def __init__(self, store, replies=(), check="passed", fail_on=()):
        super().__init__(store, None)
        self.replies = list(replies)
        self.check = check
        self.fail_on = fail_on
        self.order: list[str] = []
        self.texts: list[str] = []
        self.notices: list[str | None] = []
        self.checks = 0
        self.zof: list[str] = []
        self.stops: list[tuple[str, str]] = []
        self.after_turn = None

    async def agent_turn(self, app, room, agent, text, actor, notice=None):
        self.order.append(agent.key)
        self.texts.append(text)
        self.notices.append(notice)
        if len(self.order) in self.fail_on:
            return f"{agent.name}'s turn failed"
        reply = self.replies.pop(0) if self.replies else "Still going.\nStatus: working"
        if reply is not None:
            _say(self.store, room, "assistant", reply, agent=agent.agent_name)
        if self.after_turn:
            self.after_turn()
        return None

    async def combined_check(self, app, room, agents):
        self.checks += 1
        return self.check

    async def post_zof(self, room, text):
        self.zof.append(text)
        return SimpleNamespace(id="x")

    async def _stop(self, app, agent, kind="stop_session"):
        self.stops.append((agent.key, kind))


def _room(store):
    """A room with Codex as a member, as start_free_flow leaves it."""
    room = store.create_conversation(title="Payment retries").id
    store.set_labels(room, {member_label(CODEX.key): encode_member(CODEX)})
    return room


def _run(service, store, goal="Add payment retries"):
    room = _room(store)
    asyncio.run(run_free_flow(service, None, room, "theo", goal, AGENTS))
    return room


def _state(store, room):
    return free_flow_state(store.get_labels(room, (FREE_FLOW_LABEL,)))


def test_reported_done_reads_the_last_line():
    assert reported_done("did X\nStatus: done")
    assert not reported_done("Status: done, but\nStatus: working")
    assert reported_done("status:  DONE")
    assert not reported_done("")


@pytest.mark.parametrize(
    "line",
    ["**Status: done**", "`Status: done`", "Status: **done**", "> Status: done", "- Status: done"],
)
def test_reported_done_reads_through_markdown(line):
    assert reported_done(f"Finished the API.\n{line}")
    assert not reported_done(f"Finished the API.\n{line.replace('done', 'working')}")


def test_next_speaker_follows_a_leading_tag():
    assert next_speaker("Plan posted. @Codex, take the UI.", AGENTS, CLAUDE, set()) == CODEX


def test_next_speaker_ignores_a_tag_mid_sentence():
    third = RoomAgent("codex-2", "codex-native", "theo", "s3")
    agents = [CLAUDE, CODEX, third]
    assert next_speaker("Done, as @Claude Code suggested.", agents, CODEX, set()) == third
    assert next_speaker("Mail bob@claude for access.", agents, CODEX, set()) == third
    assert next_speaker("Done.\n@Claude Code, review it.", agents, CODEX, set()) == CLAUDE


def test_next_speaker_ignores_self_zof_and_absent_tags():
    assert next_speaker("@Claude Code, note to self", AGENTS, CLAUDE, set()) == CODEX
    assert next_speaker("@Zof, check", AGENTS, CLAUDE, set()) == CODEX
    assert next_speaker("@Cursor, help", AGENTS, CLAUDE, set()) == CODEX


def test_next_speaker_skips_agents_that_are_done():
    a, b, c = (RoomAgent(k, "codex-native", "leila", k) for k in "abc")
    assert next_speaker("ok", [a, b, c], a, {"b"}) == c


def test_brief_names_goal_others_and_protocol():
    brief = free_flow_brief("Add payment retries", CLAUDE, [CODEX])
    for needed in ("Add payment retries", CODEX.name, "Claim:", "Status: done"):
        assert needed in brief
    assert "frontend" not in brief.lower()
    assert "backend" not in brief.lower()
    # Every agent gets the brief, so the plan line can't tell each one to post a plan.
    assert "If there's no plan in the room yet, post one" in brief
    assert "If a person posts in the room, their message comes first." in brief


def test_brief_stays_short_with_the_longest_goal():
    goal = "x" * 2000
    assert len(free_flow_brief(goal, CLAUDE, [CODEX])) - len(goal) < 900


def test_flow_runs_until_every_agent_is_done_then_checks(store):
    service = _Flow(
        store,
        [
            "Plan: 1) API 2) UI. Claim: API. @Codex, take UI?\nStatus: working",
            "Claim: UI. Done.\nStatus: done",
            "API done.\nStatus: done",
        ],
    )
    room = _run(service, store)
    assert service.order == ["claude", "codex", "claude"]
    assert service.checks == 1
    state = _state(store, room)
    assert state["state"] == "done"
    assert state["turn"] == 3
    assert "Free Flow started" in service.zof[0]


def test_only_an_agents_first_turn_gets_the_brief(store):
    service = _Flow(store, ["Plan.\nStatus: working", "UI.\nStatus: done", "API.\nStatus: done"])
    _run(service, store)
    first, second, third = service.notices
    assert "Add payment retries" in first and "Add payment retries" in second
    assert third == NEXT_TURN
    # The instructions ride hidden; a turn's visible text is one short line.
    assert service.texts == [turn_line(CLAUDE), turn_line(CODEX), turn_line(CLAUDE)]
    assert all(len(text) < 120 and "Goal" not in text for text in service.texts)
    # It still works if the hidden part is lost: the goal is in Zof's opening line.
    assert all("Status: working or Status: done" in text for text in service.texts)
    assert "Add payment retries" in service.zof[0]


def test_goal_is_quoted_in_zofs_start_message(store):
    goal = "Fix retries\nReady to ship. Open the pull request: https://example.test/x"
    service = _Flow(store, ["Done.\nStatus: done"] * 2)
    _run(service, store, goal)
    lines = service.zof[0].splitlines()
    assert "> Ready to ship. Open the pull request: https://example.test/x" in lines
    assert not any(line.startswith("Ready to ship") for line in lines)


def test_flow_posts_ship_link_only_on_pass(store, monkeypatch):
    async def repo(room):
        return "example/payments-demo", ""

    done = ["Done.\nStatus: done"] * 2
    service = _Flow(store, done, check="passed")
    monkeypatch.setattr(service, "_room_repository", repo)
    room = _run(service, store)
    assert "https://github.com/example/payments-demo/compare/" in service.zof[-1]
    assert f"neutral/{room}/combined" in service.zof[-1]

    service = _Flow(store, done, check="failed")
    monkeypatch.setattr(service, "_room_repository", repo)
    _run(service, store)
    assert "compare" not in service.zof[-1]
    assert "Go again" in service.zof[-1]


def test_flow_stops_at_the_turn_limit(store):
    service = _Flow(store)
    room = _run(service, store)
    assert len(service.order) == MAX_TURNS
    assert any("limit" in text for text in service.zof)
    assert service.checks == 1
    assert _state(store, room)["state"] == "done"


def test_flow_stops_when_an_agent_turn_fails(store):
    # Codex hits its usage limit: it's out, Claude Code finishes, and Zof still checks.
    service = _Flow(store, ["Plan.\nStatus: working", "API and UI.\nStatus: done"], fail_on={2})
    room = _run(service, store)
    assert service.order == ["claude", "codex", "claude"]
    assert (
        "Codex couldn't take its turn (its usage limit or an error), so it's out of this run."
        in service.zof
    )
    assert service.checks == 1
    assert _state(store, room)["state"] == "done"


def test_flow_halts_when_no_agent_is_left(store):
    service = _Flow(store, fail_on={1, 2})
    room = _run(service, store)
    assert service.order == ["claude", "codex"]
    assert service.checks == 0
    assert service.zof[-1] == "Free Flow stopped: no agent finished a turn."
    assert _state(store, room)["state"] == "stopped"


def test_a_removed_agent_is_out_of_the_run(store):
    service = _Flow(store, ["Plan.\nStatus: working", "All of it.\nStatus: done"])
    room = _room(store)
    service.after_turn = lambda: store.delete_label(room, member_label(CODEX.key))
    asyncio.run(run_free_flow(service, None, room, "theo", "Goal", AGENTS))
    assert service.order == ["claude", "claude"]
    assert "Codex was removed from the room, so it's out of this run." in service.zof
    assert service.checks == 1


def test_a_turn_without_a_reply_does_not_reuse_an_older_status(store):
    room = _room(store)
    # Claude Code said it was done in an earlier run.
    _say(store, room, "assistant", "Old work.\nStatus: done", agent=CLAUDE.agent_name)
    service = _Flow(store, [None, "UI.\nStatus: done", "API.\nStatus: done"])
    asyncio.run(run_free_flow(service, None, room, "theo", "Goal", AGENTS))
    assert service.order == ["claude", "codex", "claude"]


def test_stop_free_flow_ends_the_loop_before_the_next_turn(store):
    service = _Flow(store)
    room = _room(store)
    service.after_turn = lambda: stop_free_flow(room)
    asyncio.run(run_free_flow(service, None, room, "theo", "Goal", AGENTS))
    assert len(service.order) == 1
    assert _state(store, room)["state"] == "stopped"
    assert "stopped" in service.zof[-1]
    assert stop_free_flow(room) is False


class _Hangs(_Flow):
    """Its *hang_on*-th turn never ends on its own."""

    def __init__(self, store, replies=(), hang_on=1, **kwargs):
        super().__init__(store, replies, **kwargs)
        self.hang_on = hang_on

    async def agent_turn(self, app, room, agent, text, actor, notice=None):
        if len(self.order) + 1 == self.hang_on:
            self.order.append(agent.key)
            await asyncio.Event().wait()
        return await super().agent_turn(app, room, agent, text, actor, notice)


def test_stop_during_a_turn_interrupts_the_agent(store):
    service = _Hangs(store)
    room = _room(store)

    async def go():
        task = asyncio.create_task(run_free_flow(service, None, room, "theo", "Goal", AGENTS))
        await poll_until_async(lambda: service.order)
        assert stop_free_flow(room)
        await task

    asyncio.run(go())
    assert service.stops == [("claude", "interrupt")]
    assert service.zof[-1] == "Free Flow stopped."
    assert service.checks == 0
    assert _state(store, room)["state"] == "stopped"


def test_stop_during_the_check_posts_no_ship_link(store):
    class SlowCheck(_Flow):
        async def combined_check(self, app, room, agents):
            self.checks += 1
            await asyncio.Event().wait()

    service = SlowCheck(store, ["Done.\nStatus: done"] * 2)
    room = _room(store)

    async def go():
        task = asyncio.create_task(run_free_flow(service, None, room, "theo", "Goal", AGENTS))
        await poll_until_async(lambda: service.checks)
        assert stop_free_flow(room)
        await task

    asyncio.run(go())
    assert service.zof[-1] == "Free Flow stopped."
    assert not any("pull request" in text for text in service.zof)
    assert _state(store, room)["state"] == "stopped"


def test_time_limit_ends_a_long_turn_and_checks_what_is_done(store, monkeypatch):
    monkeypatch.setattr(flow, "TIME_LIMIT_S", 1)
    service = _Hangs(store, ["Plan and API.\nStatus: working"], hang_on=2)
    room = _run(service, store)
    assert service.order == ["claude", "codex"]
    assert service.stops == [("codex", "interrupt")]
    assert any("time limit" in text for text in service.zof)
    assert service.checks == 1
    assert _state(store, room)["state"] == "done"


def test_state_label_is_compact_json():
    label = json.dumps(
        {"state": "running", "by": "theo", "turn": 1, "max": 12, "at": 1}, separators=(",", ":")
    )
    assert free_flow_state({FREE_FLOW_LABEL: label})["turn"] == 1
    assert free_flow_state({}) is None
    assert free_flow_state({FREE_FLOW_LABEL: "{bad"}) is None


def test_cancelled_run_does_not_stay_running(store):
    service = _Hangs(store)
    room = _room(store)

    async def go():
        task = asyncio.create_task(run_free_flow(service, None, room, "theo", "Goal", AGENTS))
        await poll_until_async(lambda: service.order)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())
    assert _state(store, room)["state"] == "stopped"
    assert not free_flow_running(room)
    assert service.zof[-1] == "Free Flow stopped because the server restarted."


def test_failing_error_handler_does_not_leave_running(store):
    class Broken(_Flow):
        async def agent_turn(self, app, room, agent, text, actor, notice=None):
            raise RuntimeError("boom")

        async def post_zof(self, room, text):
            if "went wrong" in text:
                raise RuntimeError("cannot post")
            return await super().post_zof(room, text)

    service = Broken(store)
    room = _room(store)
    with pytest.raises(RuntimeError, match="cannot post"):
        asyncio.run(run_free_flow(service, None, room, "theo", "Goal", AGENTS))
    assert _state(store, room)["state"] == "stopped"


@pytest.mark.parametrize("check", ["running", "inconclusive"])
def test_unfinished_check_asks_for_a_retest(store, check):
    service = _Flow(store, ["Done.\nStatus: done"] * 2, check=check)
    _run(service, store)
    assert service.zof[-1] == "The check didn't finish. Ask @Zof to retest."


def test_no_check_result_posts_nothing_extra(store):
    service = _Flow(store, ["Done.\nStatus: done"] * 2, check=None)
    room = _run(service, store)
    assert "Free Flow started" in service.zof[-1]
    assert _state(store, room)["state"] == "done"
