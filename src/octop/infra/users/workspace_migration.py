"""One-shot migration of agent workspaces into per-user roots.

Before per-user isolation, local agents defaulted to the host filesystem root
(``C:/`` on Windows, ``/`` on POSIX) and kept workspaces at
``{OCTOP_HOME}/agents/<id>`` or a drive-level folder. This service computes
where each local agent belongs now (``{user_root}/<agent_id>``,
``backend.root_dir={user_root}``) and, on apply, moves the directory and
rewrites the persisted config in one pass.

``plan_workspace_migration`` never writes: it reports ``skip``,
``conflict`` or ``move`` per agent so an operator can review first.
``apply_workspace_migration`` refuses to run a plan that contains a
conflict, writes a replayable manifest before touching the filesystem, then
moves directories and updates ``agents.config_json``.

Remote backends (cos/s3/oss/…), managed agents and agents without an owner are
left untouched — their workspace is not a host directory in the user's root.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from octop.infra.agents.workspace.dir import (
    local_backend_root_dir,
    workspace_dir_from_config,
)
from octop.infra.users.resource_policy import resolve_user_workspace_root

_LOCAL_BACKEND_KINDS = {"local_shell", "filesystem"}
# Text files can carry the old absolute workspace path (skill docs, scripts).
_PATH_REWRITE_SUFFIXES = frozenset(
    {".md", ".txt", ".json", ".jsonl", ".yaml", ".yml", ".py", ".sh", ".ts", ".js"}
)
_PATH_REWRITE_MAX_BYTES = 2 * 1024 * 1024

STATUS_MOVE = "move"
STATUS_SKIP = "skip"
STATUS_CONFLICT = "conflict"


@dataclass
class MigrationEntry:
    """One agent's planned move."""

    agent_id: str
    user_id: int
    username: str
    from_workspace: str
    to_workspace: str
    from_root_dir: str | None
    to_root_dir: str
    status: str
    detail: str = ""
    workspace_exists: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "user_id": self.user_id,
            "username": self.username,
            "from_workspace": self.from_workspace,
            "to_workspace": self.to_workspace,
            "from_root_dir": self.from_root_dir,
            "to_root_dir": self.to_root_dir,
            "status": self.status,
            "detail": self.detail,
            "workspace_exists": self.workspace_exists,
        }


@dataclass
class MigrationPlan:
    """Reviewed plan; ``applied=false`` until :func:`apply_workspace_migration`."""

    entries: list[MigrationEntry] = field(default_factory=list)
    per_user_root: str = ""
    applied: bool = False

    @property
    def moves(self) -> list[MigrationEntry]:
        return [entry for entry in self.entries if entry.status == STATUS_MOVE]

    @property
    def conflicts(self) -> list[MigrationEntry]:
        return [entry for entry in self.entries if entry.status == STATUS_CONFLICT]

    def as_dict(self) -> dict[str, Any]:
        return {
            "per_user_root": self.per_user_root,
            "applied": self.applied,
            "counts": {
                "move": len(self.moves),
                "skip": sum(1 for e in self.entries if e.status == STATUS_SKIP),
                "conflict": len(self.conflicts),
            },
            "entries": [entry.as_dict() for entry in self.entries],
        }


def _local_backend_kind(config: dict[str, Any]) -> str | None:
    """Backend kind when it is host-local, else ``None``.

    A missing ``backend`` means the create-time default local shell, so it
    counts as local.
    """
    backend = config.get("backend")
    if backend in (None, {}):
        return "local_shell"
    if not isinstance(backend, dict):
        return None
    kind = str(backend.get("type") or "").strip().lower()
    if kind in _LOCAL_BACKEND_KINDS:
        return kind
    if kind == "composite":
        default = backend.get("default")
        if isinstance(default, dict):
            nested = str(default.get("type") or "").strip().lower()
            if nested in _LOCAL_BACKEND_KINDS:
                return nested
    return None


def _parse_config(raw: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _non_empty_dir(path: Path) -> bool:
    try:
        return path.is_dir() and any(path.iterdir())
    except OSError:
        return False


def plan_workspace_migration(
    services: Any,
    *,
    per_user_root: str | None = None,
) -> MigrationPlan:
    """Compute per-agent workspace moves without writing anything."""
    from octop.infra.utils.host_dirs import host_path_text

    paths = services.paths
    configured_root = (per_user_root or getattr(services.config, "per_user_root", "") or "").strip()
    plan = MigrationPlan(per_user_root=configured_root)
    users: dict[int, Any] = {}

    for row in services.agent_repo.list_all(include_disabled=True):
        if row.user_id is None:
            continue
        user_id = int(row.user_id)
        if user_id not in users:
            users[user_id] = services.user_repo.get(user_id)
        owner = users[user_id]
        if owner is None:
            continue
        username = str(getattr(owner, "username", "") or "")
        if not username:
            continue

        config = _parse_config(row.config_json)
        current_workspace = workspace_dir_from_config(
            config, paths=paths, agent_id=row.agent_id, ensure=False
        )
        current_root = local_backend_root_dir(config)

        target_root = resolve_user_workspace_root(
            services.user_policy_repo,
            user_id,
            username=username,
            paths=paths,
            per_user_root=configured_root or None,
        )
        if target_root is None:
            plan.entries.append(
                MigrationEntry(
                    agent_id=row.agent_id,
                    user_id=user_id,
                    username=username,
                    from_workspace=host_path_text(current_workspace),
                    to_workspace="",
                    from_root_dir=current_root,
                    to_root_dir="",
                    status=STATUS_SKIP,
                    detail="container_deployment",
                )
            )
            continue

        target_workspace = Path(target_root) / row.agent_id
        entry = MigrationEntry(
            agent_id=row.agent_id,
            user_id=user_id,
            username=username,
            from_workspace=host_path_text(current_workspace),
            to_workspace=host_path_text(target_workspace),
            from_root_dir=current_root,
            to_root_dir=target_root,
            status=STATUS_MOVE,
            workspace_exists=current_workspace.exists(),
        )

        if _local_backend_kind(config) is None:
            entry.status = STATUS_SKIP
            entry.detail = "non_local_backend"
        elif getattr(row, "kind", "expert") == "managed":
            entry.status = STATUS_SKIP
            entry.detail = "managed_agent"
        elif current_workspace.exists() and _same_path(current_workspace, target_workspace):
            entry.status = STATUS_SKIP
            entry.detail = "already_migrated"
        elif _non_empty_dir(target_workspace) and not _same_path(
            current_workspace, target_workspace
        ):
            entry.status = STATUS_CONFLICT
            entry.detail = "target_workspace_exists"
        plan.entries.append(entry)

    return plan


def _same_path(left: Path, right: Path) -> bool:
    try:
        return Path(left).resolve() == Path(right).resolve()
    except OSError:
        return str(left) == str(right)


def _manifest_dir(paths: Any) -> Path:
    return Path(paths.root) / "workspace_migration"


def write_manifest(plan: MigrationPlan, *, paths: Any, mode: str) -> Path:
    """Persist the plan so an interrupted apply can be inspected and replayed."""
    out_dir = _manifest_dir(paths)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime())
    target = out_dir / f"{stamp}-{mode}.json"
    payload = {"mode": mode, "created_at": int(time.time()), **plan.as_dict()}
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def _rewrite_text_references(root: Path, old_prefix: str, new_prefix: str) -> int:
    """Rewrite the old absolute workspace prefix inside *root*'s text files."""
    if not old_prefix or old_prefix == new_prefix:
        return 0
    changed = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in _PATH_REWRITE_SUFFIXES:
            continue
        try:
            if path.stat().st_size > _PATH_REWRITE_MAX_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if old_prefix not in text:
            continue
        path.write_text(text.replace(old_prefix, new_prefix), encoding="utf-8")
        changed += 1
    return changed


def apply_workspace_migration(services: Any, plan: MigrationPlan) -> dict[str, Any]:
    """Move directories and rewrite config for every ``move`` entry.

    Refuses when the plan holds a conflict. Returns a summary dict; the
    manifest path is included so operators can audit or re-run.
    """
    if plan.conflicts:
        raise ValueError("plan has conflicts: " + ", ".join(e.agent_id for e in plan.conflicts))
    manifest = write_manifest(plan, paths=services.paths, mode="apply")
    moved: list[dict[str, Any]] = []
    for entry in plan.moves:
        source = Path(entry.from_workspace)
        target = Path(entry.to_workspace)
        target.parent.mkdir(parents=True, exist_ok=True)
        rewrites = 0
        if source.exists() and not _same_path(source, target):
            if target.exists():
                shutil.rmtree(target)
            shutil.move(str(source), str(target))
            rewrites = _rewrite_text_references(target, entry.from_workspace, entry.to_workspace)
        elif not source.exists():
            target.mkdir(parents=True, exist_ok=True)
        row = services.agent_repo.get(entry.agent_id)
        if row is not None:
            config = _parse_config(row.config_json)
            config["workspace_dir"] = entry.to_workspace
            backend = config.get("backend")
            if isinstance(backend, dict):
                backend = dict(backend)
                backend["root_dir"] = entry.to_root_dir
                config["backend"] = backend
            else:
                config["backend"] = {
                    "type": "local_shell",
                    "root_dir": entry.to_root_dir,
                    "virtual_mode": True,
                }
            services.agent_repo.update_config(
                entry.agent_id, config_json=json.dumps(config, ensure_ascii=False)
            )
        moved.append({**entry.as_dict(), "rewritten_files": rewrites})

    plan.applied = True
    final = write_manifest(plan, paths=services.paths, mode="applied")
    return {
        "manifest": str(manifest),
        "final_manifest": str(final),
        "moved": moved,
    }
