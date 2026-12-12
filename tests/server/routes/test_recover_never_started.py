"""Resume on a session no host ever launched says so, instead of blaming a missing runner."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from zof_neutral.errors import ErrorCode, ZofNeutralError
from zof_neutral.server.routes.sessions import routes_events


def _conv(**fields: Any) -> SimpleNamespace:
    base = {"id": "conv_1", "runner_id": None, "host_id": None, "external_session_id": None}
    return SimpleNamespace(**{**base, **fields})


async def _recover(monkeypatch: pytest.MonkeyPatch, conv: SimpleNamespace) -> ZofNeutralError:
    async def _nothing(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(routes_events, "require_session_scope", _nothing)
    monkeypatch.setattr(routes_events, "_get_runner_client", _nothing)
    monkeypatch.setattr(routes_events, "_raise_if_runner_on_another_replica", _nothing)
    monkeypatch.setattr(
        routes_events, "ensure_runner_connected", AsyncMock(return_value=(None, conv))
    )
    monkeypatch.setattr(
        routes_events,
        "_recover_side_chat_runner_via_source",
        AsyncMock(return_value=(None, conv)),
    )
    store = Mock(get_conversation=Mock(return_value=conv))
    with pytest.raises(ZofNeutralError) as raised:
        await routes_events._recover_retry_session(
            request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())),
            session_id=conv.id,
            conversation_store=store,
            runner_router=None,
            user_id=None,
            permission_store=None,
        )
    return raised.value


async def test_never_started_session_says_start_a_new_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = await _recover(monkeypatch, _conv())
    assert error.code == ErrorCode.RUNNER_UNAVAILABLE
    assert "never started" in str(error)
    assert "Start a new session" in str(error)


@pytest.mark.parametrize(
    "fields",
    [{"runner_id": "runner-1"}, {"host_id": "host-1"}, {"external_session_id": "ext-1"}],
)
async def test_session_that_ran_keeps_the_runner_message(
    monkeypatch: pytest.MonkeyPatch, fields: dict[str, str]
) -> None:
    error = await _recover(monkeypatch, _conv(**fields))
    assert error.code == ErrorCode.RUNNER_UNAVAILABLE
    assert "No runner is available to recover this session." in str(error)
