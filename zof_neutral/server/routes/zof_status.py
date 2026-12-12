"""``GET /v1/zof/status``: whether this workspace is connected to a Zof company."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from zof_neutral.server.auth import AuthProvider
from zof_neutral.server.routes._auth_helpers import require_user
from zof_neutral.server.zof_status import ZofStatus, workspace_status


def create_zof_status_router(auth_provider: AuthProvider | None) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/zof/status", response_model=ZofStatus)
    async def zof_status(request: Request, response: Response) -> ZofStatus:
        require_user(request, auth_provider)
        response.headers["Cache-Control"] = "no-store"
        return await workspace_status()

    return router
