"""Shared git subprocess helper for unit tests.

On some Windows sandboxes the bundled git ignores `cwd` for `init` and
creates the repository in the *process* cwd instead of the requested
directory. That both fails the test (the expected repo is missing) and
silently pollutes the checkout with scratch commits. `_git` refuses to
continue in that case so a broken host git skips the affected tests loudly
instead of writing into the repo.

The check looks for the repository where `git init` was asked to put it:
`<path>/.git` for a normal init, and `<path>` itself for `--bare`. A bare
init never creates a `.git` directory, so testing for `cwd/.git` alone
would skip legitimate bare repositories.

The subprocess binary honours `OCTOP_GIT_BINARY` — the same env knob that
`octop.infra.git.binary.resolve_git_binary` uses — so a test run can pin a
known-good git (see `Makefile.local`) without changing the interactive
shell's PATH.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

# `git init` options that consume the following argument as their value.
_INIT_VALUE_FLAGS = frozenset(
    {
        "-b",
        "--initial-branch",
        "--template",
        "--separate-git-dir",
        "--object-format",
        "--ref-format",
        "--config",
    }
)


def _init_repo_dir(cwd: Path, args: tuple[str, ...]) -> Path:
    """Return the directory `git init` was asked to create."""
    positional: list[str] = []
    skip_value = False
    for arg in args[1:]:
        if skip_value:
            skip_value = False
            continue
        if arg in _INIT_VALUE_FLAGS:
            skip_value = True
            continue
        if arg.startswith("-"):
            continue
        positional.append(arg)
    base = Path(positional[-1]) if positional else Path()
    if not base.is_absolute():
        base = cwd / base
    return base if "--bare" in args else base / ".git"


def _git(cwd: Path, *args: str) -> None:
    exe = os.environ.get("OCTOP_GIT_BINARY") or "git"
    subprocess.run([exe, *args], cwd=str(cwd), check=True, capture_output=True)
    if args and args[0] == "init" and not _init_repo_dir(cwd, args).exists():
        pytest.skip(
            f"host git created the repository outside {cwd} (ignored cwd); "
            "refusing to touch the checkout to avoid scratch commits"
        )
