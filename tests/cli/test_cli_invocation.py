"""Tests for :mod:`omnigent.cli_invocation`.

Followup hints must name the configured wrapper (``isaac omni stop``) when
``OMNIGENT_WRAPPER_COMMAND`` is set, and fall back to the naked binary token
otherwise so default output is unchanged.
"""

from __future__ import annotations

import pytest

from omnigent.cli_invocation import DEFAULT_CLI_NAME, WRAPPER_COMMAND_ENV, cli_invocation


def test_defaults_to_zof_neutral_when_wrapper_unset() -> None:
    assert cli_invocation(env={}) == "zof-neutral"
    assert DEFAULT_CLI_NAME == "zof-neutral"


def test_preserves_omni_alias_when_wrapper_unset() -> None:
    # A hint that spells the short ``omni`` alias keeps it verbatim.
    assert cli_invocation(name="omni", env={}) == "omni"


def test_wrapper_command_overrides_both_names() -> None:
    env = {WRAPPER_COMMAND_ENV: "isaac omni"}
    assert cli_invocation(env=env) == "isaac omni"
    assert cli_invocation(name="omni", env=env) == "isaac omni"


def test_blank_wrapper_command_is_ignored() -> None:
    assert cli_invocation(env={WRAPPER_COMMAND_ENV: "   "}) == "zof-neutral"
    assert cli_invocation(env={WRAPPER_COMMAND_ENV: ""}) == "zof-neutral"


def test_wrapper_command_is_stripped() -> None:
    assert cli_invocation(env={WRAPPER_COMMAND_ENV: "  isaac omni  "}) == "isaac omni"


def test_reads_process_environment_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WRAPPER_COMMAND_ENV, "isaac omni")
    assert cli_invocation() == "isaac omni"
    monkeypatch.delenv(WRAPPER_COMMAND_ENV, raising=False)
    assert cli_invocation() == "zof-neutral"


def test_rendered_hint_names_the_wrapper() -> None:
    env = {WRAPPER_COMMAND_ENV: "isaac omni"}
    assert f"Run `{cli_invocation(env=env)} stop`" == "Run `isaac omni stop`"
    assert f"Run `{cli_invocation(env={})} stop`" == "Run `zof-neutral stop`"


def test_zof_neutral_entry_point_resolves_to_cli_main() -> None:
    # `zof-neutral` is the CLI name; `omnigent`/`omni` stay as back-compat aliases.
    import tomllib
    from pathlib import Path

    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text())["project"]["scripts"]
    for name in ("zof-neutral", "omnigent", "omni"):
        assert scripts[name] == "omnigent.cli:main"


def test_version_and_help_name_zof_neutral() -> None:
    from click.testing import CliRunner

    from omnigent.cli import _format_version, cli

    assert _format_version().startswith("zof-neutral ")
    assert "Zof Neutral CLI." in CliRunner().invoke(cli, ["--help"]).output


def test_install_ledger_knows_the_zof_neutral_script() -> None:
    from omnigent.install_ledger import CONSOLE_SCRIPTS

    assert CONSOLE_SCRIPTS[0] == "zof-neutral"
    assert {"omnigent", "omni"} <= set(CONSOLE_SCRIPTS)
