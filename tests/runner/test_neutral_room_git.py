"""Snapshot, per-turn diff and combine for the agents' worktrees in one room."""

import asyncio
import subprocess
from pathlib import Path

import pytest

from zof_neutral.runner.neutral_room_git import RoomGitError, combine, diff, merge_base, snapshot


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(origin))
    work = tmp_path / "work"
    _git(tmp_path, "clone", str(origin), str(work))
    _git(work, "config", "user.email", "dev@example.com")
    _git(work, "config", "user.name", "Dev")
    (work / "payments").mkdir()
    (work / "payments" / "retry.py").write_text("def charge(order):\n    return bank(order)\n")
    (work / "checkout.py").write_text("def receipt(order):\n    return order\n")
    _git(work, "add", ".")
    _git(work, "commit", "-m", "start")
    _git(work, "push", "origin", "main")
    return work


def _worktree(repo: Path, name: str) -> Path:
    path = repo.parent / name
    _git(repo, "worktree", "add", "-b", f"neutral/room/{name}", str(path))
    return path


def test_snapshot_records_uncommitted_and_untracked_files_without_touching_the_worktree(repo):
    claude = _worktree(repo, "claude")
    (claude / "payments" / "retry.py").write_text(
        "def charge(order):\n    key = order.payment_id\n    return bank(order, key)\n"
    )
    (claude / "payments" / "keys.py").write_text("KEY = 1\n")
    status_before = _git(claude, "status", "--porcelain")
    head = _git(claude, "rev-parse", "HEAD")

    snap = asyncio.run(snapshot(claude, "refs/neutral/room/claude"))

    assert snap["head"] == head and snap["commit"] != head
    assert _git(claude, "status", "--porcelain") == status_before
    assert _git(claude, "rev-parse", "HEAD") == head
    assert _git(repo, "rev-parse", "refs/neutral/room/claude") == snap["commit"]
    files = asyncio.run(diff(claude, asyncio.run(merge_base(claude)), snap["commit"]))
    by_path = {file["path"]: file for file in files}
    assert by_path["payments/retry.py"]["status"] == "modified"
    assert (by_path["payments/retry.py"]["added"], by_path["payments/retry.py"]["removed"]) == (
        2,
        1,
    )
    assert "+    key = order.payment_id" in by_path["payments/retry.py"]["patch"]
    assert by_path["payments/keys.py"]["status"] == "added"


def test_an_unchanged_tree_snapshots_as_its_head(repo):
    snap = asyncio.run(snapshot(repo, "refs/neutral/room/codex"))
    assert snap["commit"] == snap["head"]


def test_combine_merges_both_agents_and_pushes_the_result(repo):
    claude, codex = _worktree(repo, "claude"), _worktree(repo, "codex")
    (claude / "payments" / "retry.py").write_text(
        "def charge(order):\n    return bank(order, order.id)\n"
    )
    (codex / "checkout.py").write_text("def receipt(order):\n    return {'order': order}\n")
    first = asyncio.run(snapshot(codex, "refs/neutral/room/codex"))["commit"]
    second = asyncio.run(snapshot(claude, "refs/neutral/room/claude"))["commit"]

    result = asyncio.run(combine(repo, [first, second], branch="neutral/room/combined"))

    assert result["conflicts"] == [] and result["pushed"] is True
    combined = result["commit"]
    assert _git(repo, "show", f"{combined}:payments/retry.py").endswith("order.id)")
    assert "{'order': order}" in _git(repo, "show", f"{combined}:checkout.py")
    origin = repo.parent / "origin.git"
    assert _git(origin, "rev-parse", "refs/heads/neutral/room/combined") == combined
    # The temporary worktree is gone.
    assert "neutral-combine-" not in _git(repo, "worktree", "list")


def test_combine_names_conflicts_and_leaves_nothing_behind(repo):
    claude, codex = _worktree(repo, "claude"), _worktree(repo, "codex")
    (claude / "checkout.py").write_text("claude\n")
    (codex / "checkout.py").write_text("codex\n")
    first = asyncio.run(snapshot(codex, "refs/neutral/room/codex"))["commit"]
    second = asyncio.run(snapshot(claude, "refs/neutral/room/claude"))["commit"]

    result = asyncio.run(combine(repo, [first, second]))

    assert result == {"commit": None, "conflicts": ["checkout.py"], "pushed": False}
    assert "neutral-combine-" not in _git(repo, "worktree", "list")


def test_combine_refuses_a_change_from_another_repository(repo):
    with pytest.raises(RoomGitError, match="push their branch"):
        asyncio.run(combine(repo, ["f" * 40]))


@pytest.mark.parametrize("ref", ["refs/heads/main", "refs/neutral/../heads/main", "refs/neutral/"])
def test_snapshot_writes_only_neutral_refs(repo, ref):
    with pytest.raises(RoomGitError):
        asyncio.run(snapshot(repo, ref))
