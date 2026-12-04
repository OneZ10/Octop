"""Tests for the per-user workspace migration service and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from octop.config import OctopConfig
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.users.workspace_migration import (
    STATUS_CONFLICT,
    STATUS_MOVE,
    STATUS_SKIP,
    apply_workspace_migration,
    load_manifest,
    plan_workspace_migration,
    rollback_workspace_migration,
)
from octop.infra.utils.paths import PathLayout


def _services(tmp_path: Path, *, per_user_root: str = ""):
    db = SqlitePool(tmp_path / "octop.db")
    run_migrations(db)
    config = OctopConfig(per_user_root=per_user_root)
    services = build_shared_services(db=db, paths=PathLayout(tmp_path / "octop"), config=config)
    return services


def _make_agent(
    services,
    *,
    agent_id: str,
    user_id: int,
    workspace: Path,
    root_dir: str,
    kind: str = "expert",
    backend_type: str = "local_shell",
) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "SOUL.md").write_text("hi", encoding="utf-8")
    services.agent_repo.create(
        agent_id=agent_id,
        user_id=user_id,
        name=agent_id,
        config_json=json.dumps(
            {
                "workspace_dir": str(workspace),
                "backend": {
                    "type": backend_type,
                    "root_dir": root_dir,
                    "virtual_mode": True,
                },
            }
        ),
        kind=kind,
    )


def test_plan_reports_moves_without_writing(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    old_ws = tmp_path / "old" / "helper"
    _make_agent(services, agent_id="helper", user_id=user_id, workspace=old_ws, root_dir="/")

    plan = plan_workspace_migration(services)

    assert len(plan.entries) == 1
    entry = plan.entries[0]
    assert entry.status == STATUS_MOVE
    assert entry.to_workspace == (tmp_path / "tenant" / "alice" / "helper").as_posix()
    assert entry.to_root_dir == (tmp_path / "tenant" / "alice").as_posix()
    # dry run leaves the old tree untouched and creates no target
    assert (old_ws / "SOUL.md").exists()
    assert not (tmp_path / "tenant").exists()


def test_plan_skips_remote_and_managed_agents(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    _make_agent(
        services,
        agent_id="remote",
        user_id=user_id,
        workspace=tmp_path / "old" / "remote",
        root_dir="/",
        backend_type="cos",
    )
    _make_agent(
        services,
        agent_id="managed",
        user_id=user_id,
        workspace=tmp_path / "old" / "managed",
        root_dir="/",
        kind="managed",
    )

    plan = plan_workspace_migration(services)

    assert {entry.agent_id: entry.status for entry in plan.entries} == {
        "remote": STATUS_SKIP,
        "managed": STATUS_SKIP,
    }
    assert {entry.detail for entry in plan.entries} == {"non_local_backend", "managed_agent"}


def test_plan_flags_conflicting_target(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    _make_agent(
        services,
        agent_id="helper",
        user_id=user_id,
        workspace=tmp_path / "old" / "helper",
        root_dir="/",
    )
    conflicting = tmp_path / "tenant" / "alice" / "helper"
    conflicting.mkdir(parents=True)
    (conflicting / "stale.txt").write_text("keep me", encoding="utf-8")

    plan = plan_workspace_migration(services)

    assert plan.conflicts and plan.conflicts[0].status == STATUS_CONFLICT
    with pytest.raises(ValueError):
        apply_workspace_migration(services, plan)


def test_apply_moves_directory_and_rewrites_config(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    old_ws = tmp_path / "old" / "helper"
    _make_agent(services, agent_id="helper", user_id=user_id, workspace=old_ws, root_dir="/")
    (old_ws / "notes.md").write_text(f"workspace was {old_ws.as_posix()}", encoding="utf-8")

    plan = plan_workspace_migration(services)
    result = apply_workspace_migration(services, plan)

    new_ws = tmp_path / "tenant" / "alice" / "helper"
    assert new_ws.is_dir()
    assert not old_ws.exists()
    assert Path(result["manifest"]).exists()
    assert result["moved"][0]["rewritten_files"] == 1
    assert (new_ws / "notes.md").read_text(encoding="utf-8") == (
        f"workspace was {new_ws.as_posix()}"
    )
    row = services.agent_repo.get("helper")
    config = json.loads(row.config_json)
    assert config["workspace_dir"] == new_ws.as_posix()
    assert config["backend"]["root_dir"] == (tmp_path / "tenant" / "alice").as_posix()


def test_container_deployment_plans_no_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_IN_CONTAINER", "1")
    services = _services(tmp_path)
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    _make_agent(
        services,
        agent_id="helper",
        user_id=user_id,
        workspace=tmp_path / "old" / "helper",
        root_dir="/",
    )

    plan = plan_workspace_migration(services)

    assert plan.moves == []
    assert plan.entries[0].detail == "container_deployment"


def test_cli_dry_run_then_apply(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / ".octop"
    monkeypatch.setenv("OCTOP_HOME", str(home))
    monkeypatch.setenv("OCTOP_PER_USER_ROOT", str(tmp_path / "tenant"))
    from octop.cli.main import cli

    # Seed a database through the same offline services the CLI uses.
    with __import__("octop.cli.support.db", fromlist=["x"]).open_cli_services() as services:
        user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
        _make_agent(
            services,
            agent_id="helper",
            user_id=user_id,
            workspace=tmp_path / "old" / "helper",
            root_dir="/",
        )

    runner = CliRunner()
    dry = runner.invoke(cli, ["admin", "migrate-workspaces"])
    assert dry.exit_code == 0, dry.output
    assert '"status": "move"' in dry.output
    # dry run leaves the source directory in place
    assert (tmp_path / "old" / "helper").is_dir()
    assert not (tmp_path / "tenant").exists()

    applied = runner.invoke(cli, ["admin", "migrate-workspaces", "--apply"])
    assert applied.exit_code == 0, applied.output
    assert (tmp_path / "tenant" / "alice" / "helper").is_dir()


def test_apply_records_original_config_for_rollback(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    old_ws = tmp_path / "old" / "helper"
    _make_agent(services, agent_id="helper", user_id=user_id, workspace=old_ws, root_dir="/")

    plan = plan_workspace_migration(services)
    result = apply_workspace_migration(services, plan)
    manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))

    entry = manifest["entries"][0]
    assert entry["from_root_dir"] == "/"
    assert entry["had_backend"] is True


def test_rollback_moves_workspace_back_and_restores_config(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    old_ws = tmp_path / "old" / "helper"
    _make_agent(services, agent_id="helper", user_id=user_id, workspace=old_ws, root_dir="/")
    (old_ws / "notes.md").write_text(f"workspace was {old_ws.as_posix()}", encoding="utf-8")

    plan = plan_workspace_migration(services)
    applied = apply_workspace_migration(services, plan)
    restored = rollback_workspace_migration(services, load_manifest(applied["manifest"]))

    assert old_ws.is_dir()
    assert not (tmp_path / "tenant" / "alice" / "helper").exists()
    assert (old_ws / "notes.md").read_text(encoding="utf-8") == (
        f"workspace was {old_ws.as_posix()}"
    )
    config = json.loads(services.agent_repo.get("helper").config_json)
    assert config["workspace_dir"] == old_ws.as_posix()
    assert config["backend"]["root_dir"] == "/"
    assert Path(restored["final_manifest"]).exists()


def test_rollback_refuses_when_source_exists(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    user_id = services.user_repo.create(username="alice", password_hash="h", role="user")
    old_ws = tmp_path / "old" / "helper"
    _make_agent(services, agent_id="helper", user_id=user_id, workspace=old_ws, root_dir="/")

    plan = plan_workspace_migration(services)
    applied = apply_workspace_migration(services, plan)
    old_ws.mkdir(parents=True, exist_ok=True)
    (old_ws / "keep.txt").write_text("do not merge", encoding="utf-8")

    with pytest.raises(ValueError):
        rollback_workspace_migration(services, load_manifest(applied["manifest"]))
    assert (old_ws / "keep.txt").exists()


def test_plan_skips_user_with_unsafe_username(tmp_path: Path) -> None:
    services = _services(tmp_path, per_user_root=str(tmp_path / "tenant"))
    # create() does not validate the username shape, so a legacy row can name a
    # path segment that would escape the per-user root. The planner must skip it.
    user_id = services.user_repo.create(username="../escape", password_hash="h", role="user")
    _make_agent(
        services,
        agent_id="helper",
        user_id=user_id,
        workspace=tmp_path / "old" / "helper",
        root_dir="/",
    )

    plan = plan_workspace_migration(services)

    assert plan.entries == []


def test_cli_rejects_rollback_together_with_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / ".octop"))
    from octop.cli.main import cli

    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    result = CliRunner().invoke(
        cli, ["admin", "migrate-workspaces", "--rollback", str(manifest), "--apply"]
    )

    assert result.exit_code != 0
    assert "mutually exclusive" in result.output
