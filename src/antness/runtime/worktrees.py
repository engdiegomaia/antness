"""Safe local Git worktree isolation and fast-forward integration."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from antness.runtime.process import ProcessExecutor, ProcessRequest, ProcessResult, ProcessStatus

_COMMIT_PATTERN = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_GIT_TIMEOUT_SECONDS = 30
_GIT_OUTPUT_LIMIT = 65_536
_PASSTHROUGH_ENVIRONMENT = (
    "HOME",
    "PATH",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "USERPROFILE",
    "WINDIR",
)


class GitWorktreeError(RuntimeError):
    """Git worktree operation could not proceed without risking user changes."""


@dataclass(frozen=True, slots=True)
class GitWorktreeHandle:
    """Identity of an isolated worktree and the source revision it started from."""

    repository: Path
    path: Path
    base_commit: str
    handle_id: str


class GitWorktreeManager:
    """Manage detached worktrees and integrate only safe fast-forward changes.

    Creation leaves the source worktree unchanged, including dirty user files.
    Integration refuses to proceed unless the source is still clean and at the
    recorded base commit. Removal never forces away worktree changes.
    """

    def __init__(self, executor: ProcessExecutor | None = None) -> None:
        self._executor = executor or ProcessExecutor()
        self._handles: dict[str, tuple[Path, Path, str]] = {}

    def create(self, source: Path, destination: Path, base_commit: str) -> GitWorktreeHandle:
        """Create a detached worktree at ``destination`` from a full commit hash."""
        repository = self._repository_root(source)
        commit = self._resolve_commit(repository, base_commit)
        worktree_path = self._new_destination(repository, destination)
        worktree_path.parent.mkdir(parents=True, exist_ok=True)

        self._run(repository, "worktree", "add", "--detach", str(worktree_path), commit)
        created = worktree_path.resolve(strict=True)
        if self._repository_root(created) != created:
            raise GitWorktreeError("created worktree path does not match its repository root")
        if self._common_git_directory(repository) != self._common_git_directory(created):
            raise GitWorktreeError("created worktree is not registered with the source repository")
        if self._head(created) != commit:
            raise GitWorktreeError("created worktree HEAD does not match the requested base commit")
        handle_id = uuid4().hex
        self._handles[handle_id] = (repository, created, commit)
        return GitWorktreeHandle(
            repository=repository,
            path=created,
            base_commit=commit,
            handle_id=handle_id,
        )

    def integrate(self, handle: GitWorktreeHandle) -> str:
        """Fast-forward the source branch to the worktree commit if it is safe."""
        repository, worktree_path = self._validate_handle(handle)
        if self._head(repository) != handle.base_commit:
            raise GitWorktreeError("source HEAD changed since worktree isolation")
        if self._is_dirty(repository):
            raise GitWorktreeError("source worktree has uncommitted or ignored files; integration refused")
        if self._is_dirty(worktree_path):
            raise GitWorktreeError("worktree has uncommitted or ignored files; preserve them first")

        worktree_head = self._head(worktree_path)
        if worktree_head == handle.base_commit:
            raise GitWorktreeError("worktree has no commits to integrate")
        if not self._is_ancestor(repository, handle.base_commit, worktree_head):
            raise GitWorktreeError("worktree HEAD is not a descendant of the isolation base")

        if self._head(repository) != handle.base_commit:
            raise GitWorktreeError("source HEAD changed during integration preflight")
        if self._is_dirty(repository):
            raise GitWorktreeError(
                "source worktree became dirty or gained ignored files during integration preflight"
            )
        self._run(repository, "merge", "--ff-only", worktree_head)
        if self._head(repository) != worktree_head:
            raise GitWorktreeError("source HEAD did not reach the isolated worktree commit")
        if self._is_dirty(repository):
            raise GitWorktreeError("source worktree became dirty or gained ignored files during integration")
        return worktree_head

    def remove(self, handle: GitWorktreeHandle) -> None:
        """Remove a clean registered worktree after its edits are serialized."""
        repository, worktree_path = self._validate_handle(handle)
        if self._is_dirty(worktree_path):
            raise GitWorktreeError("worktree has uncommitted or ignored files; removal refused")
        worktree_head = self._head(worktree_path)
        source_head = self._head(repository)
        if not self._is_ancestor(repository, worktree_head, source_head):
            raise GitWorktreeError("worktree has unintegrated commits; removal refused")
        if self._head(repository) != source_head:
            raise GitWorktreeError("source HEAD changed during removal preflight")
        if self._head(worktree_path) != worktree_head:
            raise GitWorktreeError("worktree HEAD changed during removal preflight")
        if self._is_dirty(worktree_path):
            raise GitWorktreeError("worktree became dirty or gained ignored files during removal preflight")
        self._run(repository, "worktree", "remove", "--", str(worktree_path))
        self._handles.pop(handle.handle_id, None)

    def _repository_root(self, source: Path) -> Path:
        if not isinstance(source, Path):
            raise TypeError("source must be a pathlib.Path")
        try:
            resolved_source = source.resolve(strict=True)
        except OSError as error:
            raise GitWorktreeError("source repository path does not exist") from error
        if not resolved_source.is_dir():
            raise GitWorktreeError("source repository path must be a directory")
        root_text = self._run(resolved_source, "rev-parse", "--show-toplevel")
        root = Path(root_text).resolve(strict=True)
        if not root.is_dir():
            raise GitWorktreeError("Git repository root is not a directory")
        return root

    def _resolve_commit(self, repository: Path, commit: str) -> str:
        if not isinstance(commit, str) or not _COMMIT_PATTERN.fullmatch(commit.lower()):
            raise GitWorktreeError("base_commit must be a full 40- or 64-character hexadecimal commit ID")
        resolved = self._run(repository, "rev-parse", "--verify", f"{commit.lower()}^{{commit}}")
        if not _COMMIT_PATTERN.fullmatch(resolved) or resolved != commit.lower():
            raise GitWorktreeError("base_commit did not resolve to the requested commit")
        return resolved

    def _new_destination(self, repository: Path, destination: Path) -> Path:
        if not isinstance(destination, Path):
            raise TypeError("destination must be a pathlib.Path")
        if destination.name in {"", ".", ".."}:
            raise GitWorktreeError("destination must name a new directory")
        parent = destination.absolute().parent
        try:
            parent_resolved = parent.resolve(strict=True)
        except OSError as error:
            raise GitWorktreeError("destination parent directory must already exist") from error
        path = parent_resolved / destination.name
        if path.exists() or path.is_symlink():
            raise GitWorktreeError("destination already exists")
        if path == repository or repository in path.parents:
            raise GitWorktreeError("worktree destination must be outside the source repository")
        return path

    def _validate_handle(self, handle: GitWorktreeHandle) -> tuple[Path, Path]:
        if not isinstance(handle, GitWorktreeHandle):
            raise TypeError("handle must be a GitWorktreeHandle")
        if not isinstance(handle.repository, Path) or not isinstance(handle.path, Path):
            raise GitWorktreeError("worktree handle paths must be pathlib.Path values")
        repository = self._repository_root(handle.repository)
        try:
            if handle.path.is_symlink():
                raise GitWorktreeError("worktree path must not be a symlink")
            worktree_path = handle.path.resolve(strict=True)
        except OSError as error:
            raise GitWorktreeError("worktree path does not exist") from error
        if not worktree_path.is_dir():
            raise GitWorktreeError("worktree path must be a directory")
        if worktree_path == repository or repository in worktree_path.parents:
            raise GitWorktreeError("worktree path must be outside the source repository")
        if self._common_git_directory(repository) != self._common_git_directory(worktree_path):
            raise GitWorktreeError("worktree handle belongs to a different repository")
        if not isinstance(handle.base_commit, str) or not _COMMIT_PATTERN.fullmatch(
            handle.base_commit
        ):
            raise GitWorktreeError("worktree handle has an invalid base commit")
        if not isinstance(handle.handle_id, str) or not re.fullmatch(r"[0-9a-f]{32}", handle.handle_id):
            raise GitWorktreeError("worktree handle has an invalid identity")
        if self._handles.get(handle.handle_id) != (repository, worktree_path, handle.base_commit):
            raise GitWorktreeError("worktree handle was not created by this manager")
        return repository, worktree_path

    def _common_git_directory(self, repository: Path) -> Path:
        value = Path(self._run(repository, "rev-parse", "--git-common-dir"))
        if not value.is_absolute():
            value = repository / value
        return value.resolve(strict=True)

    def _head(self, repository: Path) -> str:
        value = self._run(repository, "rev-parse", "--verify", "HEAD")
        if not _COMMIT_PATTERN.fullmatch(value):
            raise GitWorktreeError("Git returned an invalid HEAD commit ID")
        return value

    def _is_dirty(self, repository: Path) -> bool:
        return bool(
            self._run(
                repository,
                "status",
                "--porcelain=v1",
                "--untracked-files=all",
                "--ignored=matching",
            )
        )

    def _is_ancestor(self, repository: Path, base_commit: str, head_commit: str) -> bool:
        result = self._execute(
            repository,
            "merge-base",
            "--is-ancestor",
            base_commit,
            head_commit,
        )
        if result.ok:
            return True
        if result.status is ProcessStatus.FAILED and result.returncode == 1:
            return False
        self._raise_git_error(result, "merge-base")
        return False

    def _run(self, repository: Path, *arguments: str) -> str:
        result = self._execute(repository, *arguments)
        self._raise_git_error_if_needed(result, arguments[0])
        return result.stdout.strip()

    def _execute(self, repository: Path, *arguments: str) -> ProcessResult:
        return self._executor.execute(
            ProcessRequest(
                argv=("git", *arguments),
                cwd=repository,
                timeout_seconds=_GIT_TIMEOUT_SECONDS,
                max_output_bytes=_GIT_OUTPUT_LIMIT,
                environment={
                    name: os.environ[name]
                    for name in _PASSTHROUGH_ENVIRONMENT
                    if name in os.environ
                },
                inherit_environment=False,
            )
        )

    def _raise_git_error_if_needed(self, result: ProcessResult, command: str) -> None:
        if not result.ok:
            self._raise_git_error(result, command)
        if result.stdout_truncated or result.stderr_truncated:
            raise GitWorktreeError("Git output exceeded the configured limit")

    @staticmethod
    def _raise_git_error(result: ProcessResult, command: str) -> None:
        detail = result.stderr.strip()[:1000]
        suffix = f": {detail}" if detail else ""
        raise GitWorktreeError(f"git {command} failed with {result.status.value}{suffix}")
