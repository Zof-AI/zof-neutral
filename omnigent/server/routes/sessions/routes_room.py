"""The people and coding agents in a Neutral room, and adding or removing an agent."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from omnigent.errors import ErrorCode, OmnigentError
from omnigent.server.auth import LEVEL_EDIT, LEVEL_READ, AuthProvider
from omnigent.server.neutral_free_flow import start_free_flow, stop_free_flow
from omnigent.server.neutral_rooms import MEMBER_ROOM_LABEL, RoomService
from omnigent.server.routes._auth_helpers import get_user_id, require_access
from omnigent.stores import ConversationStore
from omnigent.stores.permission_store import PermissionStore
from omnigent.util.uuid import parse_uuid


class AddRoomAgent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    harness: str
    # A model the agent's own login can use, e.g. when its default needs another plan.
    model: str | None = Field(default=None, min_length=1, max_length=64)


class StartFreeFlow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: str = Field(min_length=1, max_length=2000)


def register_room_routes(
    router: APIRouter,
    store: ConversationStore,
    auth: AuthProvider | None,
    permissions: PermissionStore | None,
    rooms: RoomService,
) -> None:
    router.add_event_handler("shutdown", rooms.shutdown)

    async def room_for(request: Request, session_id: str, level: int) -> tuple[Any, str | None]:
        room = parse_uuid(session_id)
        if room is None:
            raise OmnigentError("Session not found", code=ErrorCode.NOT_FOUND)
        user_id = get_user_id(request, auth)
        await require_access(user_id, room, level, permissions, store)
        conv = await asyncio.to_thread(store.get_conversation, room)
        if conv is None or conv.labels.get(MEMBER_ROOM_LABEL):
            # A member agent's own session is not a room.
            raise OmnigentError("Session not found", code=ErrorCode.NOT_FOUND)
        return conv, user_id

    @router.get("/sessions/{session_id}/members")
    async def room_members(request: Request, session_id: str) -> dict[str, Any]:
        conv, user_id = await room_for(request, session_id, LEVEL_READ)
        return await asyncio.to_thread(rooms.members, conv, user_id)

    @router.post("/sessions/{session_id}/agents", status_code=201)
    async def add_room_agent(
        request: Request, session_id: str, body: AddRoomAgent
    ) -> dict[str, Any]:
        conv, user_id = await room_for(request, session_id, LEVEL_EDIT)
        if user_id is None:
            raise OmnigentError("Sign in to add an agent.", code=ErrorCode.FORBIDDEN)
        agent = await rooms.add(conv, user_id, body.harness, body.model)
        owner = await asyncio.to_thread(rooms.owner, conv.id)
        return await asyncio.to_thread(rooms.describe, conv.id, agent, user_id, owner)

    @router.delete("/sessions/{session_id}/agents/{key}", status_code=204)
    async def remove_room_agent(request: Request, session_id: str, key: str) -> Response:
        conv, user_id = await room_for(request, session_id, LEVEL_EDIT)
        if user_id is None:
            raise OmnigentError("Sign in to remove an agent.", code=ErrorCode.FORBIDDEN)
        await rooms.remove(request.app, conv, user_id, key)
        return Response(status_code=204)

    @router.post("/sessions/{session_id}/free-flow", status_code=201)
    async def start_room_free_flow(
        request: Request, session_id: str, body: StartFreeFlow
    ) -> dict[str, Any]:
        conv, user_id = await room_for(request, session_id, LEVEL_EDIT)
        if user_id is None:
            raise OmnigentError("Sign in to start Free Flow.", code=ErrorCode.FORBIDDEN)
        agents = await start_free_flow(rooms, request, conv, user_id, body.goal)
        return {"state": "running", "agents": agents}

    @router.delete("/sessions/{session_id}/free-flow", status_code=204)
    async def stop_room_free_flow(request: Request, session_id: str) -> Response:
        conv, _ = await room_for(request, session_id, LEVEL_EDIT)
        if not stop_free_flow(conv.id):
            raise OmnigentError("Free Flow isn't running in this room.", code=ErrorCode.NOT_FOUND)
        return Response(status_code=204)
