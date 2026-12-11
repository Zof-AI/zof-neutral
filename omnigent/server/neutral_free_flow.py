"""Free Flow: a person gives one goal, the room's agents take turns and organize themselves,
then Zof checks the combined change and offers a Ship link on a pass."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import Awaitable
from typing import Any, TypeVar

from omnigent.entities import Conversation
from omnigent.errors import ErrorCode, OmnigentError
from omnigent.server.neutral_rooms import (
    RoomAgent,
    RoomService,
    _aliases,
    _item_text,
    default_agent,
    publish_members_changed,
    room_members,
    sentence_tags,
)

_logger = logging.getLogger(__name__)

FREE_FLOW_LABEL = "neutral.free_flow"
MAX_TURNS = 12
TIME_LIMIT_S = 45 * 60

_DONE = re.compile(r"^status:\s*done\b", re.I)
# custom-lint: disable-next=workspace-scoped-cache -- room ids are globally unique
_stops: dict[str, asyncio.Event] = {}
_Result = TypeVar("_Result")


def free_flow_state(labels: dict[str, str]) -> dict[str, Any] | None:
    """The room's Free Flow state (``state``, ``by``, ``turn``, ``max``, ``at``), if any."""
    try:
        state = json.loads(labels.get(FREE_FLOW_LABEL, ""))
    except ValueError:
        return None
    return state if isinstance(state, dict) else None


def free_flow_brief(goal: str, me: RoomAgent, others: list[RoomAgent]) -> str:
    """What an agent is told on its first turn: the goal and how to coordinate, no roles."""
    names = ", ".join(agent.name for agent in others) or "nobody else"
    return (
        f"Free Flow. Goal: {goal}\n\n"
        f"You are {me.name}. Also in this room: {names}. Nobody has a fixed role, so agree "
        "who does what among yourselves.\n"
        "- If there's no plan in the room yet, post one; otherwise amend it and claim.\n"
        "- Start your part with a line Claim: <what you take> so no one repeats it.\n"
        "- Keep your changes small.\n"
        "- To hand over, start a sentence with one agent's tag, for example: "
        "@Codex, take the UI.\n"
        "- If a person posts in the room, their message comes first.\n"
        "- End every reply with a last line: Status: working or Status: done. "
        "Say Status: done only when your part is finished and nothing is left for you.\n"
        "Zof checks the combined change when everyone is done."
    )


# Later turns: the brief is already in the agent's session.
NEXT_TURN = (
    "Your turn in Free Flow. Read what's new in the room, continue your part, "
    "end with Status: working or Status: done."
)


def turn_line(agent: RoomAgent) -> str:
    """The short line that starts *agent*'s turn; the brief or NEXT_TURN rides hidden.

    It stands alone if the hidden part is lost: the goal is in Zof's opening line.
    """
    return (
        f"Free Flow: {agent.name}'s turn. Read the room and continue; "
        "end with Status: working or Status: done."
    )


def reported_done(text: str) -> bool:
    """Whether the reply's last non-empty line is ``Status: done``, markdown aside."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    # Agents dress the line up: **Status: done**, `Status: done`, > or - in front.
    line = re.sub(r"[*`_]", "", lines[-1]).lstrip("> -\t")
    return _DONE.match(line) is not None


def next_speaker(
    reply: str, agents: list[RoomAgent], last: RoomAgent, done: set[str]
) -> RoomAgent:
    """The agent a reply hands over to, else the next one in order who isn't done.

    Only a tag that starts the reply or a sentence hands over, as in a person's message.
    """
    by_key = {agent.key: agent for agent in agents}
    for _, tagged in sentence_tags(reply, _aliases(agents)):
        if tagged.kind == "agent" and tagged.target != last.key:
            return by_key[tagged.target]
    start = agents.index(last)
    order = agents[start + 1 :] + agents[: start + 1]
    return next((agent for agent in order if agent.key not in done), order[0])


def free_flow_running(room: str) -> bool:
    """Whether a run is live in this server (the label alone can outlive a restart)."""
    return room in _stops


def free_flow_label(state: str, actor: str, turn: int, started: int) -> str:
    """The compact JSON stored in the room's Free Flow label."""
    label = {"state": state, "by": actor, "turn": turn, "max": MAX_TURNS, "at": started}
    return json.dumps(label, separators=(",", ":"))


def stop_free_flow(room: str) -> bool:
    """Ask the room's run to end now, mid-turn included; whether one was running."""
    stop = _stops.get(room)
    if stop is None:
        return False
    stop.set()
    return True


async def _unless_stopped(
    work: Awaitable[_Result], stop: asyncio.Event, timeout: float | None = None
) -> tuple[bool, _Result | None]:
    """Run *work* until it ends, *stop* is set or *timeout* passes; whether it ended."""
    task = asyncio.ensure_future(work)
    waiter = asyncio.ensure_future(stop.wait())
    try:
        await asyncio.wait({task, waiter}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        finished = task.done()
    finally:
        waiter.cancel()
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    return finished, task.result() if finished else None


def _member_keys(service: RoomService, room: str) -> set[str]:
    conv = service.store.get_conversation(room)
    return {agent.key for agent in room_members(conv.labels if conv else {})}


async def run_free_flow(
    service: RoomService,
    app: Any,
    room: str,
    actor: str,
    goal: str,
    agents: list[RoomAgent],
) -> None:
    """Run the agents' turns on *goal*, then check the combined change.

    An agent that can't take a turn or leaves the room is out of the run; the others
    go on, and the run halts only when none is left.
    """
    stop = _stops.setdefault(room, asyncio.Event())
    started = int(time.time())
    turn = 0
    # The caller has already marked the room running.
    current = "running"
    everyone = list(agents)
    agents = list(agents)
    done: set[str] = set()
    speaker = agents[0]

    async def mark(state: str) -> None:
        nonlocal current
        current = state
        value = free_flow_label(state, actor, turn, started)
        await asyncio.to_thread(service.store.set_labels, room, {FREE_FLOW_LABEL: value})
        publish_members_changed(room)

    async def halt(why: str | None = None) -> None:
        # A person's Stop needs no reason after it.
        await service.post_zof(room, f"Free Flow stopped: {why}." if why else "Free Flow stopped.")
        await mark("stopped")

    def drop(agent: RoomAgent) -> None:
        nonlocal speaker
        if speaker is agent and len(agents) > 1:
            speaker = next_speaker("", agents, agent, done)
        agents.remove(agent)
        done.discard(agent.key)

    try:
        async with service._turn_locks.setdefault(room, asyncio.Lock()):
            names = ", ".join(agent.name for agent in agents)
            # Quoted, so a goal can't read as Zof's own words.
            quoted = "\n".join(f"> {line}" for line in goal.splitlines())
            await service.post_zof(
                room,
                f"Free Flow started with this goal:\n\n{quoted}\n\n{names} will plan and "
                "split the work themselves. Zof checks the combined change when they're done.",
            )
            await mark("running")
            deadline = time.monotonic() + TIME_LIMIT_S
            took: set[str] = set()
            briefed: set[str] = set()
            limit = ""
            time_limit = f"Free Flow reached its {TIME_LIMIT_S // 60} minute time limit."
            while any(agent.key not in done for agent in agents):
                if turn >= MAX_TURNS:
                    limit = f"Free Flow reached its limit of {MAX_TURNS} turns."
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    limit = time_limit
                    break
                if stop.is_set():
                    return await halt()
                if not await asyncio.to_thread(service._still_allowed, actor, room):
                    return await halt("the person who started it no longer has access")
                present = await asyncio.to_thread(_member_keys, service, room)
                removed = [a for a in agents if not a.default and a.key not in present]
                for agent in removed:
                    await service.post_zof(
                        room, f"{agent.name} was removed from the room, so it's out of this run."
                    )
                    drop(agent)
                if removed:
                    continue
                others = [agent for agent in agents if agent is not speaker]
                first = speaker.key not in briefed
                # Only the agent reads its instructions; the room shows the short line.
                notice = free_flow_brief(goal, speaker, others) if first else NEXT_TURN
                briefed.add(speaker.key)
                before = await asyncio.to_thread(service._latest_reply, room, speaker)
                turn_text = turn_line(speaker)
                finished, failed = await _unless_stopped(
                    service.agent_turn(app, room, speaker, turn_text, actor, notice=notice),
                    stop,
                    left,
                )
                if not finished:
                    # End the agent's turn too, not only the wait for it.
                    await service._stop(app, speaker, "interrupt")
                    if stop.is_set():
                        return await halt()
                    limit = time_limit
                    break
                turn += 1
                if failed is not None:
                    await service.post_zof(
                        room,
                        f"{speaker.name} couldn't take its turn (its usage limit or an error), "
                        "so it's out of this run.",
                    )
                    drop(speaker)
                    await mark("running")
                    continue
                took.add(speaker.key)
                item = await asyncio.to_thread(service._latest_reply, room, speaker)
                # A turn that posted nothing mustn't reuse an older reply's status.
                fresh = item is not None and (before is None or item.id != before.id)
                reply = _item_text(item) if fresh and item else ""
                (done.add if reported_done(reply) else done.discard)(speaker.key)
                await mark("running")
                speaker = next_speaker(reply, agents, speaker, done)
            if limit:
                await service.post_zof(room, limit)
            if not took:
                return await halt("no agent finished a turn")
            if stop.is_set():
                return await halt()
            present = await asyncio.to_thread(_member_keys, service, room)
            # The room's own agent is the base every change is combined on.
            checked = [a for a in everyone if a.default or (a.key in present and a.key in took)]
            finished, status = await _unless_stopped(
                service.combined_check(app, room, checked), stop
            )
            if not finished:
                return await halt()
            repo = (await service._room_repository(room))[0] if status == "passed" else None
            if repo:
                # shortcut: assumes main is the base branch.
                await service.post_zof(
                    room,
                    "Ready to ship. Open the pull request: "
                    f"https://github.com/{repo}/compare/main...neutral/{room}/combined?expand=1",
                )
            elif status == "failed":
                await service.post_zof(
                    room,
                    "The combined change isn't ready to ship. Ask the agents to fix it, "
                    "then press Go again.",
                )
            elif status in ("running", "inconclusive"):
                await service.post_zof(room, "The check didn't finish. Ask @Zof to retest.")
            await mark("done")
    except asyncio.CancelledError:
        # The server is shutting down; tell the room if it still can, without holding it up.
        with contextlib.suppress(Exception):
            await asyncio.wait_for(
                service.post_zof(room, "Free Flow stopped because the server restarted."), 5
            )
        raise
    except Exception:
        _logger.exception("free flow failed room=%s", room)
        await service.post_zof(room, "Free Flow stopped because something went wrong.")
        await mark("stopped")
    finally:
        if current == "running":
            # Cancelled, or the error handler failed: don't leave the room locked as running.
            try:
                await mark("stopped")
            except Exception:
                _logger.exception("could not mark free flow stopped room=%s", room)
        _stops.pop(room, None)


async def start_free_flow(
    service: RoomService, request: Any, conv: Conversation, actor: str, goal: str
) -> list[str]:
    """Add the agents ready on *actor*'s computer, start them, and begin the run.

    Only the room's own agent and *actor*'s agents take part: another person's agent
    runs on their computer and login. Returns the names of the agents taking part.
    """
    room = conv.id
    async with service._member_locks.setdefault(room, asyncio.Lock()):
        if free_flow_running(room):
            raise OmnigentError(
                "Free Flow is already running in this room.", code=ErrorCode.CONFLICT
            )
        fresh = await asyncio.to_thread(service.store.get_conversation, room) or conv
        owner = await asyncio.to_thread(service.owner, room)
        default = default_agent(fresh, owner)
        if default is None:
            raise OmnigentError(
                "Free Flow needs a room with a coding agent.", code=ErrorCode.INVALID_INPUT
            )
        # Zof combines every change on the room's computer, so the agents must run there.
        if not await asyncio.to_thread(service.on_room_host, request.app, fresh, actor):
            raise OmnigentError(
                "Free Flow runs on the room's computer, which isn't connected right now."
                if actor == owner
                else "Free Flow runs on the room's computer. Ask the room's owner to start it.",
                code=ErrorCode.CONFLICT,
            )
        own = [member for member in room_members(fresh.labels) if member.added_by == actor]
        ready = await asyncio.to_thread(service.ready_harnesses, request.app, fresh, actor)
        wanted = [h for h in ready if h not in {agent.harness for agent in [default, *own]}]
        if 1 + len(own) + len(wanted) < 2:
            raise OmnigentError(
                "Free Flow needs at least two coding agents that are ready on your computer.",
                code=ErrorCode.INVALID_INPUT,
            )
        added: list[RoomAgent] = []
        try:
            for harness in wanted:
                added.append(await asyncio.to_thread(service._add, fresh, actor, harness, None))
                fresh = await asyncio.to_thread(service.store.get_conversation, room) or fresh
            agents = [default]
            for member in room_members(fresh.labels):
                if member.added_by == actor:
                    agents.append(await service.ensure_member_session(request, fresh, member))
        except Exception:
            # A start that fails leaves the room as it was.
            for agent in added:
                with contextlib.suppress(Exception):
                    latest = await asyncio.to_thread(service.store.get_conversation, room)
                    await service._remove(request.app, latest or fresh, actor, agent.key)
            raise
        # Registered before any await so a second start sees the run.
        _stops[room] = asyncio.Event()
        try:
            value = free_flow_label("running", actor, 0, int(time.time()))
            await asyncio.to_thread(service.store.set_labels, room, {FREE_FLOW_LABEL: value})
            publish_members_changed(room)
            task = asyncio.create_task(
                run_free_flow(service, request.app, room, actor, goal, agents),
                name=f"neutral-free-flow-{room}",
            )
        except BaseException:
            _stops.pop(room, None)
            raise
        service._tasks.add(task)
        task.add_done_callback(service._tasks.discard)
    return [agent.name for agent in agents]
