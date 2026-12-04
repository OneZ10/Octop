"""Makefile must derive REPO_ROOT from MAKEFILE_LIST, not the shell pwd.

GNU make on Windows decodes $(shell) output with the ANSI code page, which
corrupts non-ASCII checkout paths before recipes such as cd $(DASHBOARD_DIR)
run. These tests pin the Makefile-list derivation so the regression cannot
silently return.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MAKEFILE = REPO_ROOT / "Makefile"

pytestmark = pytest.mark.skipif(shutil.which("make") is None, reason="GNU make is not installed")


def _make_print(var: str) -> str:
    """Return the value make computes for VAR without running any recipe.

    Reads the printed make database (make -pn) instead of an include probe:
    GNU make cannot include a path containing non-ASCII characters on Windows,
    which is the very bug this module pins. make writes the database in the
    system ANSI code page on Windows (UTF-8 elsewhere). Under PYTHONUTF8=1 the
    preferred encoding reports utf-8 while make still emits GBK, so decode
    explicitly by platform rather than trusting the preferred encoding.
    """
    out = subprocess.run(
        ["make", "-C", str(REPO_ROOT), "-pn"],
        capture_output=True,
        check=True,
    )
    encoding = "gbk" if os.name == "nt" else "utf-8"
    text = out.stdout.decode(encoding, errors="replace")
    prefix = var + " := "
    for line in text.splitlines():
        if line.startswith(prefix):
            return line[len(prefix) :].strip()
    raise AssertionError(var + " not found in make database")


def test_makefile_does_not_derive_repo_root_from_shell_pwd() -> None:
    text = MAKEFILE.read_text(encoding="utf-8")
    repo_root_line = next(line for line in text.splitlines() if line.startswith("REPO_ROOT"))
    assert "$(shell pwd)" not in repo_root_line
    assert "MAKEFILE_LIST" in repo_root_line


def test_repo_root_resolves_to_the_real_checkout() -> None:
    value = _make_print("REPO_ROOT")
    assert Path(value) == REPO_ROOT
    # The derived path must be usable: these exist only under the real root.
    assert (Path(value) / "pyproject.toml").is_file()
    assert (Path(value) / "dashboard" / "package.json").is_file()


def test_dashboard_dir_is_repo_root_slash_dashboard() -> None:
    value = _make_print("DASHBOARD_DIR")
    assert Path(value) == REPO_ROOT / "dashboard"
    assert chr(92) not in value
