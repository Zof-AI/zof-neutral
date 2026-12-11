"""Neutral integration with the Zof Copilot service."""

from omnigent.errors import ErrorCode, OmnigentError

DIRECT_RESPONSE_PREFIX = "zof_speaker_"
# Messages a room stores for its member agents: a person's routed message and each reply.
ROOM_AGENT_RESPONSE_PREFIX = "room_agent_"


def reject_direct_response_id(response_id: str) -> None:
    if response_id.strip().startswith(DIRECT_RESPONSE_PREFIX):
        raise OmnigentError("This response ID is reserved for Zof", code=ErrorCode.INVALID_INPUT)
    if response_id.strip().startswith(ROOM_AGENT_RESPONSE_PREFIX):
        raise OmnigentError(
            "This response ID is reserved for room agents", code=ErrorCode.INVALID_INPUT
        )
