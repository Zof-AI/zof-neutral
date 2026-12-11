"""People and agents in one signed-in room: the member list, access, and routing."""

from unittest.mock import AsyncMock
from uuid import uuid4

import httpx

from omnigent.server.auth import LEVEL_READ
from omnigent.server.neutral_rooms import RoomAgent, RoomService
from tests.server.helpers import install_recording_runner
from tests.server.integration.test_mcp_proxy import _shared_advisory_room
from tests.server.integration.test_mcp_proxy import accounts_app as accounts_app


def message(text):
    return {
        "type": "message",
        "data": {
            "role": "user",
            "stable_id": uuid4().hex,
            "content": [{"type": "input_text", "text": text}],
        },
    }


async def test_people_add_tag_and_remove_agents_in_a_room(accounts_app, db_uri, monkeypatch):
    app = accounts_app.app
    transport = httpx.ASGITransport(app=app)
    leila, theo, reader = "leila@example.test", "theo@example.test", "reader@example.test"
    native_inputs = []

    async def on_native(request):
        native_inputs.append(request)
        return httpx.Response(202, json={"queued": True})

    async def created(self, request, conv, agent):
        # The member session is made by the person who added the agent.
        assert agent.added_by == theo
        return RoomAgent(agent.key, agent.harness, theo, "member-session", added_at=agent.added_at)

    runs = []

    async def run(self, app, room, turns, actor, source, default, members):
        runs.append((actor, turns, [m.session_id for m in members]))

    monkeypatch.setattr(RoomService, "_create_member", created)
    monkeypatch.setattr(RoomService, "_run", run)
    monkeypatch.setattr("omnigent.server.routes.sessions._ensure_runner_relay_ready", AsyncMock())
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        sid, cookies, _ = await _shared_advisory_room(
            client, db_uri, "codex-native", [leila, theo, reader]
        )
        app.state.permission_store.grant(reader, sid, LEVEL_READ)
        base = f"/v1/sessions/{sid}"
        async with install_recording_runner(monkeypatch, on_native).client:
            members = await client.get(f"{base}/members", headers=cookies[reader])
            assert members.status_code == 200, members.text
            body = members.json()
            assert {person["id"] for person in body["people"]} >= {"admin", leila, theo, reader}
            assert body["people"][0]["role"] == "owner"
            assert [(a["name"], a["default"], a["removable"]) for a in body["agents"]] == [
                ("Codex", True, False)
            ]
            assert {a["harness"] for a in body["addable"]} == {"claude-native", "codex-native"}

            # Reading the room isn't enough to add an agent.
            denied = await client.post(
                f"{base}/agents", headers=cookies[reader], json={"harness": "claude-native"}
            )
            assert denied.status_code == 403
            added = await client.post(
                f"{base}/agents", headers=cookies[theo], json={"harness": "claude-native"}
            )
            assert added.status_code == 201, added.text
            agent = added.json()
            assert (agent["key"], agent["name"], agent["status"], agent["added_by"]) == (
                "claude",
                "Claude Code",
                "offline",
                theo,
            )
            assert agent["removable"] is True
            unknown = await client.post(
                f"{base}/agents", headers=cookies[theo], json={"harness": "cursor-native"}
            )
            assert unknown.status_code == 400

            # Anyone who may edit the room may tag Theo's agent; Zof then waits for it.
            sent = await client.post(
                f"{base}/events",
                headers=cookies[leila],
                json=message("@Claude Code, reuse the payment ID. @Zof, retest."),
            )
            assert sent.status_code == 202, sent.text
            actor, turns, sessions = runs[-1]
            assert actor == leila
            assert [(turn.kind, turn.target) for turn in turns] == [
                ("agent", "claude"),
                ("zof", "zof"),
            ]
            assert sessions == ["member-session"]
            # The room's own agent received nothing.
            assert native_inputs == []
            items = (await client.get(f"{base}/items", headers=cookies[reader])).json()["data"]
            routed = [item for item in items if item.get("role") == "user"][-1]
            assert routed["response_id"].startswith("room_agent_")
            assert routed["created_by"] == leila

            # A reader can't tag an agent.
            blocked = await client.post(
                f"{base}/events", headers=cookies[reader], json=message("@Claude Code, go.")
            )
            assert blocked.status_code in {403, 404}
            assert len(runs) == 1

            # Leila neither added it nor owns the room.
            refused = await client.delete(f"{base}/agents/claude", headers=cookies[leila])
            assert refused.status_code == 403
            removed = await client.delete(f"{base}/agents/claude", headers=cookies[theo])
            assert removed.status_code == 204
            after = (await client.get(f"{base}/members", headers=cookies[theo])).json()
            assert [a["key"] for a in after["agents"]] == ["codex"]
            gone = await client.delete(f"{base}/agents/claude", headers=cookies[theo])
            assert gone.status_code == 404

            # Clients can't post replies under a room agent's byline.
            forged = await client.post(
                f"{base}/events",
                headers=cookies[leila],
                json={
                    "type": "external_assistant_message",
                    "data": {
                        "response_id": "room_agent_" + "0" * 32,
                        "agent": "claude-native-ui",
                        "content": [{"type": "output_text", "text": "forged"}],
                    },
                },
            )
            assert forged.status_code in {400, 403, 404}
