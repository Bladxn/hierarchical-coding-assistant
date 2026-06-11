"""Isolated experiment workspaces.

Every experiment runs in a fresh ``git clone`` of the target repo at the
preregistered base ref — clones (not worktrees) so a replication shares no
mutable state with the original run. Patches are applied as whole-file
edits and committed; the resulting *tree* sha is deterministic for a given
base + edits, which is what the replication tripwire compares.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from swarm.artifacts import FileEdit


class GitError(RuntimeError):
    pass


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


_COMMIT_FLAGS = [
    "-c",
    "user.email=swarm@local",
    "-c",
    "user.name=swarm",
    "-c",
    "commit.gpgsign=false",
]


class Workspace:
    def __init__(self, path: Path, *, _owned: bool = True):
        self.path = path
        self._owned = _owned

    @classmethod
    def create(
        cls, target_repo: Path | str, base_ref: str, root: Path | None = None
    ) -> "Workspace":
        tmp = Path(tempfile.mkdtemp(prefix="swarm-ws-", dir=root))
        dest = tmp / "repo"
        proc = subprocess.run(
            ["git", "clone", "--quiet", "--no-hardlinks", str(target_repo), str(dest)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if proc.returncode != 0:
            shutil.rmtree(tmp, ignore_errors=True)
            raise GitError(f"clone failed: {proc.stderr.strip()}")
        _git(dest, "-c", "advice.detachedHead=false", "checkout", "--quiet", base_ref)
        return cls(dest)

    def head_sha(self) -> str:
        return _git(self.path, "rev-parse", "HEAD")

    def tree_sha(self) -> str:
        return _git(self.path, "rev-parse", "HEAD^{tree}")

    def apply_edits(self, edits: list[FileEdit]) -> tuple[str, str]:
        """Write edits, commit, return (commit_sha, tree_sha)."""
        for edit in edits:
            target = self.path / edit.path
            if not target.resolve().is_relative_to(self.path.resolve()):
                raise GitError(f"edit escapes workspace: {edit.path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(edit.new_content)
        _git(self.path, "add", "-A")
        _git(self.path, *_COMMIT_FLAGS, "commit", "--quiet", "-m", "swarm: experiment patch")
        return self.head_sha(), self.tree_sha()

    def read_text(self, rel_path: str) -> str:
        return (self.path / rel_path).read_text()

    def cleanup(self) -> None:
        if self._owned:
            shutil.rmtree(self.path.parent, ignore_errors=True)

    def __enter__(self) -> "Workspace":
        return self

    def __exit__(self, *exc) -> None:
        self.cleanup()
