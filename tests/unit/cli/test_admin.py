"""CLI coverage for ``octop admin migrate-workspaces``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from octop.cli.main import cli
from octop.cli.support.db import open_cli_services


def _seed_agent(home: Path, root: Path) -> Path:
    """Create one user plus one agent whose workspace still lives outside the root."""
    workspace = root / "old" / "helper"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "SOUL.md").write_text("hi", encoding="utf-8")
    with open_cli_services(home) as services:
        user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
        services.agent_repo.create(
            agent_id="helper",
            user_id=user_id,
            name="helper",
            config_json=json.dumps(
                {
                    "workspace_dir": str(workspace),
                    "backend": {
                        "type": "local_shell",
                        "root_dir": "/",
                        "virtual_mode": True,
                    },
                }
            ),
            kind="expert",
        )
    return workspace


@pytest.fixture()
def seeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    home = tmp_path / ".octop"
    tenant = tmp_path / "tenant"
    monkeypatch.setenv("OCTOP_HOME", str(home))
    monkeypatch.setenv("OCTOP_PER_USER_ROOT", str(tenant))
    workspace = _seed_agent(home, tmp_path)
    return home, tenant, workspace


def test_migrate_workspaces_help_documents_rollback() -> None:
    result = CliRunner().invoke(cli, ["admin", "migrate-workspaces", "--help"])

    assert result.exit_code == 0
    assert "--apply" in result.output
    assert "--rollback" in result.output


def test_migrate_workspaces_dry_run_writes_nothing(seeded: tuple[Path, Path, Path]) -> None:
    home, tenant, workspace = seeded

    result = CliRunner().invoke(cli, ["admin", "migrate-workspaces"])

    assert result.exit_code == 0, result.output
    assert "dry run" in result.output
    assert (workspace / "SOUL.md").exists()
    assert not tenant.exists()
    # A reviewed plan is still recorded for the manifest trail.
    assert list((home / "workspace_migration").glob("*-dry-run.json"))


def test_migrate_workspaces_apply_then_rollback(seeded: tuple[Path, Path, Path]) -> None:
    home, tenant, workspace = seeded
    runner = CliRunner()

    applied = runner.invoke(cli, ["admin", "migrate-workspaces", "--apply"])

    assert applied.exit_code == 0, applied.output
    moved = tenant / "alice" / "helper"
    assert moved.is_dir()
    assert not workspace.exists()
    manifests = sorted((home / "workspace_migration").glob("*-apply.json"))
    assert manifests

    rolled = runner.invoke(cli, ["admin", "migrate-workspaces", "--rollback", str(manifests[-1])])

    assert rolled.exit_code == 0, rolled.output
    assert workspace.is_dir()
    assert not moved.exists()
    assert list((home / "workspace_migration").glob("*-rolled-back.json"))


def test_migrate_workspaces_rollback_reports_bad_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / ".octop"))
    manifest = tmp_path / "broken.json"
    manifest.write_text("[]", encoding="utf-8")

    result = CliRunner().invoke(cli, ["admin", "migrate-workspaces", "--rollback", str(manifest)])

    assert result.exit_code != 0
    assert "not a JSON object" in result.output
