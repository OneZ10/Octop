"""Tests for admin expert push: audience resolution, copy creation and lifecycle."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from deepagents.backends.local_shell import LocalShellBackend
from octop_harness.backends.workspace import BackendWorkspace

from octop.config import OctopConfig
from octop.infra.agents.experts.push import (
    archive_push,
    list_pushes_for_expert,
    push_published_expert,
    resolve_push_audience,
    resolve_push_targets,
    set_push_disabled,
)
from octop.infra.agents.experts.snapshot_store import persist_snapshot_dir
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import Role, User
from octop.infra.utils.paths import PathLayout


class _FakeRegistry:
    """Minimal agent registry stand-in: creates a workspace and seeds files."""

    def __init__(self, root: Path, services: Any) -> None:
        self._root = root
        self._services = services
        self.workspaces: dict[str, BackendWorkspace] = {}

    async def create(
        self, spec: Any, *, defer_bootstrap: bool = False, workspace_initializer: Any = None
    ) -> Any:
        agent_id = spec.agent_id or f"agent-{len(self.workspaces) + 1}"
        self._services.agent_repo.create(
            agent_id=agent_id,
            user_id=spec.user_id,
            name=spec.name,
            description=spec.description,
            published_expert_id=spec.published_expert_id,
        )
        root = self._root / agent_id
        root.mkdir(parents=True, exist_ok=True)
        workspace = BackendWorkspace(
            LocalShellBackend(root_dir=str(root), virtual_mode=False), root
        )
        self.workspaces[agent_id] = workspace
        if workspace_initializer is not None:
            await workspace_initializer(SimpleNamespace(agent_id=agent_id), workspace)
        self._created = True
        return SimpleNamespace(
            id=1,
            agent_id=agent_id,
            user_id=spec.user_id,
            name=spec.name,
            description=spec.description,
            default_model=spec.default_model,
            last_state="stopped",
        )

    def validate_skill_package_ids(self, ids: Any) -> list[str]:
        return list(ids or [])

    def assert_backend_supports_skill_packages(self, backend: Any) -> None:
        return None

    def workspace_for_agent(self, agent_id: str) -> BackendWorkspace | None:
        return self.workspaces.get(agent_id)

    def is_bootstrapped(self, agent_id: str) -> bool:
        return False


@pytest.fixture
def services(tmp_path: Path):
    paths = PathLayout(tmp_path / "octop")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    run_migrations(db)
    return build_shared_services(db=db, paths=paths, config=OctopConfig())


def _seed_user(services: Any, username: str, role: str = "user") -> int:
    return services.user_repo.create(username=username, role=role)


def _seed_published(services: Any, *, name: str = "Teacher") -> str:
    staging = Path(tempfile.mkdtemp(prefix="octop-push-snapshot-"))
    try:
        (staging / "SOUL.md").write_bytes(b"# Teacher\n")
        (staging / "manifest.json").write_bytes(json.dumps({"name": name}).encode("utf-8"))
        persist_snapshot_dir(services.control_file_repo, "exp1", staging)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    services.published_expert_repo.create(
        id="exp1", slug="teacher", name=name, created_by="1", source_agent_id=None
    )
    return "exp1"


def test_resolve_push_targets_by_role_and_group(services: Any) -> None:
    admin_id = _seed_user(services, "root", role="admin")
    alice = _seed_user(services, "alice", role="user")
    _seed_user(services, "carol", role="user")
    group = services.user_group_repo.create(name="G", description=None)
    services.user_group_member_repo.add(group.user_group_id, alice)

    by_role = resolve_push_targets(services, audience="role", role="user")
    assert sorted(t.username for t in by_role) == ["alice", "carol"]

    by_group = resolve_push_targets(services, audience="group", group_id=group.user_group_id)
    assert [t.username for t in by_group] == ["alice"]

    by_user = resolve_push_targets(services, audience="user", user_ids=[alice])
    assert [t.username for t in by_user] == ["alice"]

    everyone = resolve_push_targets(services, audience="all")
    assert {t.username for t in everyone} == {"root", "alice", "carol"}
    assert admin_id not in {t.user_id for t in by_role}


def test_resolve_push_targets_skips_disabled_and_already_pushed(services: Any) -> None:
    _seed_published(services)
    alice = _seed_user(services, "alice")
    bob = _seed_user(services, "bob")
    services.user_repo.set_disabled(bob, True)
    services.expert_push_repo.create(
        push_id="p1",
        published_expert_id="exp1",
        target_user_id=alice,
        agent_id="a1",
        pushed_by=1,
    )

    targets = resolve_push_targets(services, audience="all", published_expert_id="exp1")
    assert targets == []

    again = resolve_push_targets(
        services, audience="all", published_expert_id="exp1", include_already_pushed=True
    )
    assert [t.username for t in again] == ["alice"]


@pytest.mark.asyncio
async def test_push_creates_private_copy_and_flags_it(services: Any, tmp_path: Path) -> None:
    expert_id = _seed_published(services)
    alice = _seed_user(services, "alice")
    registry = _FakeRegistry(tmp_path / "agents", services)
    actor = User(id=1, username="root", role=Role.ADMIN, display_name=None)

    result = await push_published_expert(
        services=services,
        registry=registry,
        actor=actor,
        published_expert_id=expert_id,
        audience="user",
        user_ids=[alice],
    )

    assert result["counts"] == {"created": 1, "updated": 0, "skipped": 0, "failed": 0}, json.dumps(
        result["outcomes"], ensure_ascii=False
    )
    agent_id = result["outcomes"][0]["agent_id"]
    row = services.agent_repo.get(agent_id)
    assert row is not None and row.user_id == alice
    assert row.pushed_by_user_id == 1
    assert services.agent_repo.count_by_user(alice) == 0
    assert services.expert_push_repo.get_by_pair(expert_id, alice) is not None


@pytest.mark.asyncio
async def test_second_push_refreshes_in_place_and_backs_up_user_edits(
    services: Any, tmp_path: Path
) -> None:
    expert_id = _seed_published(services)
    alice = _seed_user(services, "alice")
    registry = _FakeRegistry(tmp_path / "agents", services)
    actor = User(id=1, username="root", role=Role.ADMIN, display_name=None)

    first = await push_published_expert(
        services=services,
        registry=registry,
        actor=actor,
        published_expert_id=expert_id,
        audience="user",
        user_ids=[alice],
    )
    agent_id = first["outcomes"][0]["agent_id"]
    workspace = registry.workspace_for_agent(agent_id)
    assert workspace is not None
    await workspace.aupload_many([("SOUL.md", b"# my own edit\n")])

    second = await push_published_expert(
        services=services,
        registry=registry,
        actor=actor,
        published_expert_id=expert_id,
        audience="user",
        user_ids=[alice],
        include_already_pushed=True,
    )

    assert second["counts"]["updated"] == 1
    assert second["outcomes"][0]["agent_id"] == agent_id
    assert services.agent_repo.count_by_user(alice) == 0
    backup = await workspace.adownload_bytes("SOUL.md")
    assert backup == b"# Teacher\n"
    backups = list((tmp_path / "agents" / agent_id).glob("SOUL.md.bak-*"))
    assert backups and backups[0].read_text(encoding="utf-8") == "# my own edit\n"


def test_list_pushes_exposes_target_and_status(services: Any) -> None:
    _seed_published(services)
    alice = _seed_user(services, "alice")
    services.expert_push_repo.create(
        push_id="p1",
        published_expert_id="exp1",
        target_user_id=alice,
        agent_id="a1",
        pushed_by=1,
    )
    rows = list_pushes_for_expert(services, "exp1")
    assert rows[0]["target_username"] == "alice"
    assert rows[0]["status"] == "pending"


def test_disable_and_archive_update_agent_and_row(services: Any) -> None:
    _seed_published(services)
    alice = _seed_user(services, "alice")
    services.agent_repo.create(agent_id="a1", user_id=alice, name="A")
    services.expert_push_repo.create(
        push_id="p1",
        published_expert_id="exp1",
        target_user_id=alice,
        agent_id="a1",
        pushed_by=1,
    )

    set_push_disabled(services, "p1", disabled=True)
    assert services.expert_push_repo.get("p1").status == "disabled"
    assert services.agent_repo.get("a1").enabled == 0

    set_push_disabled(services, "p1", disabled=False)
    assert services.expert_push_repo.get("p1").status == "installed"
    assert services.agent_repo.get("a1").enabled == 1

    with pytest.raises(OctopError) as exc:
        archive_push(services, "p1", user_id=alice + 999)
    assert exc.value.code is ErrorCode.FORBIDDEN
    archive_push(services, "p1", user_id=alice)
    assert services.expert_push_repo.get("p1").status == "archived"


def test_resolve_push_audience_reports_every_skip_reason(services: Any) -> None:
    _seed_published(services)
    root = _seed_user(services, "root", role="admin")
    alice = _seed_user(services, "alice")
    _seed_user(services, "bob")
    sleeping = _seed_user(services, "carol")
    services.user_repo.set_disabled(sleeping, True)
    services.expert_push_repo.create(
        push_id="p1",
        published_expert_id="exp1",
        target_user_id=alice,
        agent_id="a1",
        pushed_by=root,
    )

    resolved = resolve_push_audience(
        services,
        audience="all",
        published_expert_id="exp1",
        exclude_user_ids=(root,),
    )
    assert [t.username for t in resolved.targets] == ["bob"]
    assert resolved.self_excluded == 1
    assert [t.username for t in resolved.already_pushed] == ["alice"]
    assert resolved.disabled == 1

    # An explicit user_ids selection is honoured as given, the actor included.
    explicit = resolve_push_audience(
        services, audience="user", user_ids=[root], exclude_user_ids=(root,)
    )
    assert [t.username for t in explicit.targets] == ["root"]
    assert explicit.self_excluded == 0


@pytest.mark.asyncio
async def test_failed_push_row_does_not_block_retry(services: Any, tmp_path: Path) -> None:
    expert_id = _seed_published(services)
    alice = _seed_user(services, "alice")
    registry = _FakeRegistry(tmp_path / "agents", services)
    actor = User(id=1, username="root", role=Role.ADMIN, display_name=None)
    services.expert_push_repo.create(
        push_id="p_failed",
        published_expert_id=expert_id,
        target_user_id=alice,
        agent_id="",
        pushed_by=1,
        status="failed",
    )

    result = await push_published_expert(
        services=services,
        registry=registry,
        actor=actor,
        published_expert_id=expert_id,
        audience="user",
        user_ids=[alice],
    )

    assert result["counts"]["created"] == 1
    rows = services.expert_push_repo.list_by_published(expert_id)
    assert len(rows) == 1
    assert rows[0].status == "installed" and rows[0].push_id != "p_failed"


@pytest.mark.asyncio
async def test_push_to_all_skips_actor_and_explains_empty_rerun(
    services: Any, tmp_path: Path
) -> None:
    expert_id = _seed_published(services)
    root = _seed_user(services, "root", role="admin")
    _seed_user(services, "alice")
    registry = _FakeRegistry(tmp_path / "agents", services)
    actor = User(id=root, username="root", role=Role.ADMIN, display_name=None)

    first = await push_published_expert(
        services=services,
        registry=registry,
        actor=actor,
        published_expert_id=expert_id,
        audience="all",
    )
    assert first["counts"]["created"] == 1
    assert [o["username"] for o in first["outcomes"]] == ["alice"]
    assert first["excluded"]["self"] == 1

    again = await push_published_expert(
        services=services,
        registry=registry,
        actor=actor,
        published_expert_id=expert_id,
        audience="all",
    )
    assert again["counts"] == {"created": 0, "updated": 0, "skipped": 0, "failed": 0}
    assert again["outcomes"] == []
    assert [u["username"] for u in again["excluded"]["already_pushed"]] == ["alice"]
    assert again["excluded"]["self"] == 1
