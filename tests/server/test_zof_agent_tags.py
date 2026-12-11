"""A tag for a native agent that is not the room's agent."""

import pytest

from omnigent.server.schemas import SessionEventInput
from omnigent.server.zof_speaker import addressed_absent_agent, direct_question


def _event(text: str) -> SessionEventInput:
    return SessionEventInput(
        type="message",
        data={"role": "user", "content": [{"type": "input_text", "text": text}]},
    )


@pytest.mark.parametrize(
    "text",
    [
        "@claude hello",
        "@Claude who are you?",
        "@Claude Code, add retries",
        "@claude-code hi",
        "@claudecode",
    ],
)
def test_claude_tag_in_codex_room_is_absent(text):
    assert addressed_absent_agent(text, "codex-native") == "Claude"
    assert direct_question(_event(text), "codex-native") == text


@pytest.mark.parametrize(
    ("text", "harness"),
    [
        ("@claude hello", "claude-native"),
        ("@codex hello", "codex-native"),
        ("please ask @claude later", "codex-native"),
        ("@claudette hello", "codex-native"),
        ("@zof hello", "codex-native"),
        ("@someone hello", "codex-native"),
        ("@claude hello", None),
    ],
)
def test_other_messages_keep_their_route(text, harness):
    assert addressed_absent_agent(text, harness) is None


def test_untagged_message_still_reaches_room_agent():
    assert direct_question(_event("hello"), "codex-native") is None
