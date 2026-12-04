"""Shared git subprocess helper for unit tests.

On some Windows sandboxes the bundled git ignores `cwd` for `init` and
creates the repository in the *process* cwd instead of tmp_path. That both
fails the test (tmp has no .git) and silently pollutes the checkout with
scratch commits. `_git` refuses to continue in that case so a broken host
git skips the affected tests loudly instead of writing into the repo.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True)
    if args and args[0] == "init" and not (cwd / ".git").exists():
        pytest.skip(
            f"host git created the repository outside {cwd} (ignored cwd); "
            "refusing to touch the checkout to avoid scratch commits"
        )
