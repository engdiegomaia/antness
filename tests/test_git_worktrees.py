from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from antness.runtime import GitWorktreeError, GitWorktreeManager

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="Git is required")


def git(repo: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def repository(path: Path) -> tuple[Path, str]:
    path.mkdir()
    git(path, "init", "--initial-branch=main")
    git(path, "config", "user.name", "Antness Test")
    git(path, "config", "user.email", "antness-test@example.invalid")
    (path / "source.txt").write_text("base\n", encoding="utf-8")
    git(path, "add", "source.txt")
    git(path, "commit", "-m", "initial")
    return path, git(path, "rev-parse", "HEAD")


def isolated_path(path: Path) -> Path:
    parent = path / "isolated"
    parent.mkdir()
    return parent / "agent-task"


def test_create_preserves_dirty_source_changes_and_checks_out_the_requested_commit(
    tmp_path: Path,
) -> None:
    source, base = repository(tmp_path / "source")
    source_file = source / "source.txt"
    source_file.write_text("user edit\n", encoding="utf-8")
    untracked_file = source / "user-notes.txt"
    untracked_file.write_text("keep this\n", encoding="utf-8")
    before_status = git(source, "status", "--porcelain=v1", "--untracked-files=all")

    handle = GitWorktreeManager().create(
        source,
        isolated_path(tmp_path),
        base,
    )

    assert source_file.read_text(encoding="utf-8") == "user edit\n"
    assert untracked_file.read_text(encoding="utf-8") == "keep this\n"
    assert git(source, "status", "--porcelain=v1", "--untracked-files=all") == before_status
    assert (handle.path / "source.txt").read_text(encoding="utf-8") == "base\n"
    assert git(handle.path, "rev-parse", "HEAD") == base


def test_git_environment_overrides_cannot_redirect_repository_commands(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source, base = repository(tmp_path / "source")
    redirected, redirected_base = repository(tmp_path / "redirected")
    with monkeypatch.context() as patcher:
        patcher.setenv("GIT_DIR", str(redirected / ".git"))
        patcher.setenv("GIT_WORK_TREE", str(redirected))
        patcher.setenv("GIT_INDEX_FILE", str(redirected / ".git" / "index"))
        handle = GitWorktreeManager().create(source, isolated_path(tmp_path), base)

    assert handle.repository == source.resolve()
    assert git(source, "rev-parse", "HEAD") == base
    assert git(redirected, "rev-parse", "HEAD") == redirected_base


def test_fast_forward_integration_applies_worktree_commit_when_source_is_clean(
    tmp_path: Path,
) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    (handle.path / "source.txt").write_text("agent result\n", encoding="utf-8")
    git(handle.path, "add", "source.txt")
    git(handle.path, "commit", "-m", "agent change")
    worktree_head = git(handle.path, "rev-parse", "HEAD")

    integrated_head = manager.integrate(handle)

    assert integrated_head == worktree_head
    assert git(source, "rev-parse", "HEAD") == worktree_head
    assert (source / "source.txt").read_text(encoding="utf-8") == "agent result\n"
    assert git(source, "status", "--porcelain=v1", "--untracked-files=all") == ""


def test_integration_refuses_and_preserves_dirty_source_worktree(tmp_path: Path) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    (handle.path / "source.txt").write_text("agent result\n", encoding="utf-8")
    git(handle.path, "add", "source.txt")
    git(handle.path, "commit", "-m", "agent change")
    source_file = source / "source.txt"
    source_file.write_text("new user work\n", encoding="utf-8")
    before_status = git(source, "status", "--porcelain=v1", "--untracked-files=all")

    with pytest.raises(GitWorktreeError, match="source worktree has uncommitted or ignored files"):
        manager.integrate(handle)

    assert source_file.read_text(encoding="utf-8") == "new user work\n"
    assert git(source, "status", "--porcelain=v1", "--untracked-files=all") == before_status
    assert git(source, "rev-parse", "HEAD") == base


def test_integration_refuses_when_source_head_advanced_since_isolation(tmp_path: Path) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    (handle.path / "source.txt").write_text("agent result\n", encoding="utf-8")
    git(handle.path, "add", "source.txt")
    git(handle.path, "commit", "-m", "agent change")

    (source / "source.txt").write_text("separate source commit\n", encoding="utf-8")
    git(source, "add", "source.txt")
    git(source, "commit", "-m", "source change")
    source_head = git(source, "rev-parse", "HEAD")
    source_contents = (source / "source.txt").read_text(encoding="utf-8")

    with pytest.raises(GitWorktreeError, match="source HEAD changed"):
        manager.integrate(handle)

    assert git(source, "rev-parse", "HEAD") == source_head
    assert (source / "source.txt").read_text(encoding="utf-8") == source_contents


def test_integration_rechecks_for_source_changes_after_ancestry_preflight(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    (handle.path / "source.txt").write_text("agent result\n", encoding="utf-8")
    git(handle.path, "add", "source.txt")
    git(handle.path, "commit", "-m", "agent change")
    original_is_ancestor = manager._is_ancestor

    def edit_source_after_ancestry(repo: Path, base_commit: str, head_commit: str) -> bool:
        result = original_is_ancestor(repo, base_commit, head_commit)
        (source / "source.txt").write_text("concurrent user edit\n", encoding="utf-8")
        return result

    monkeypatch.setattr(manager, "_is_ancestor", edit_source_after_ancestry)

    with pytest.raises(
        GitWorktreeError,
        match="source worktree became dirty or gained ignored files during integration preflight",
    ):
        manager.integrate(handle)

    assert (source / "source.txt").read_text(encoding="utf-8") == "concurrent user edit\n"
    assert git(source, "rev-parse", "HEAD") == base


def test_handle_cannot_be_reused_for_a_different_registered_worktree(tmp_path: Path) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    first_path = tmp_path / "isolated-first"
    second_path = tmp_path / "isolated-second"
    first_path.mkdir()
    second_path.mkdir()
    first = manager.create(source, first_path / "task", base)
    second = manager.create(source, second_path / "task", base)
    forged = replace(first, path=second.path)

    with pytest.raises(GitWorktreeError, match="was not created by this manager"):
        manager.integrate(forged)

    manager.remove(second)
    manager.remove(first)


def test_creation_rejects_paths_inside_repository_and_existing_paths(tmp_path: Path) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()

    with pytest.raises(GitWorktreeError, match="outside the source repository"):
        manager.create(source, source / "nested-worktree", base)
    with pytest.raises(GitWorktreeError, match="already exists"):
        manager.create(source, source, base)


def test_remove_refuses_dirty_worktree_and_removes_clean_worktree(tmp_path: Path) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    work_file = handle.path / "source.txt"
    work_file.write_text("uncommitted agent edit\n", encoding="utf-8")

    with pytest.raises(GitWorktreeError, match="worktree has uncommitted or ignored files"):
        manager.remove(handle)

    assert work_file.read_text(encoding="utf-8") == "uncommitted agent edit\n"
    work_file.write_text("base\n", encoding="utf-8")
    manager.remove(handle)

    assert not handle.path.exists()
    assert str(handle.path) not in git(source, "worktree", "list", "--porcelain")


def test_remove_refuses_clean_worktree_with_unintegrated_commits(tmp_path: Path) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    (handle.path / "source.txt").write_text("preserve committed work\n", encoding="utf-8")
    git(handle.path, "add", "source.txt")
    git(handle.path, "commit", "-m", "isolated result")
    isolated_head = git(handle.path, "rev-parse", "HEAD")

    with pytest.raises(GitWorktreeError, match="worktree has unintegrated commits"):
        manager.remove(handle)

    assert handle.path.exists()
    assert git(handle.path, "rev-parse", "HEAD") == isolated_head
    assert (handle.path / "source.txt").read_text(encoding="utf-8") == "preserve committed work\n"
    assert git(source, "rev-parse", "HEAD") == base


def test_remove_refuses_to_delete_ignored_worktree_files(tmp_path: Path) -> None:
    source, _ = repository(tmp_path / "source")
    (source / ".gitignore").write_text("local.data\n", encoding="utf-8")
    git(source, "add", ".gitignore")
    git(source, "commit", "-m", "ignore local data")
    base = git(source, "rev-parse", "HEAD")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    ignored_file = handle.path / "local.data"
    ignored_file.write_text("preserve ignored data\n", encoding="utf-8")

    with pytest.raises(GitWorktreeError, match="uncommitted or ignored files"):
        manager.remove(handle)

    assert ignored_file.read_text(encoding="utf-8") == "preserve ignored data\n"
    assert handle.path.exists()


def test_remove_refuses_when_source_head_moves_during_preflight(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    (handle.path / "source.txt").write_text("integrated work\n", encoding="utf-8")
    git(handle.path, "add", "source.txt")
    git(handle.path, "commit", "-m", "isolated change")
    worktree_head = git(handle.path, "rev-parse", "HEAD")
    manager.integrate(handle)
    original_is_ancestor = manager._is_ancestor

    def move_source_after_check(repo: Path, ancestor: str, descendant: str) -> bool:
        result = original_is_ancestor(repo, ancestor, descendant)
        git(source, "update-ref", "refs/heads/main", base, worktree_head)
        return result

    monkeypatch.setattr(manager, "_is_ancestor", move_source_after_check)

    with pytest.raises(GitWorktreeError, match="source HEAD changed during removal preflight"):
        manager.remove(handle)

    assert handle.path.exists()
    assert git(handle.path, "rev-parse", "HEAD") == worktree_head
    assert git(source, "rev-parse", "HEAD") == base
    assert (handle.path / "source.txt").read_text(encoding="utf-8") == "integrated work\n"


def test_remove_rechecks_head_when_worktree_changes_during_preflight(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source, base = repository(tmp_path / "source")
    manager = GitWorktreeManager()
    handle = manager.create(source, isolated_path(tmp_path), base)
    original_is_ancestor = manager._is_ancestor

    def commit_after_check(repo: Path, ancestor: str, descendant: str) -> bool:
        result = original_is_ancestor(repo, ancestor, descendant)
        if repo == source.resolve():
            (handle.path / "source.txt").write_text("concurrent commit\n", encoding="utf-8")
            git(handle.path, "add", "source.txt")
            git(handle.path, "commit", "-m", "concurrent isolated work")
        return result

    monkeypatch.setattr(manager, "_is_ancestor", commit_after_check)

    with pytest.raises(GitWorktreeError, match="worktree HEAD changed during removal preflight"):
        manager.remove(handle)

    assert handle.path.exists()
    assert (handle.path / "source.txt").read_text(encoding="utf-8") == "concurrent commit\n"
    assert git(source, "rev-parse", "HEAD") == base
