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

``rollback_workspace_migration`` replays an applied manifest backwards: it
moves each workspace back to its recorded source and restores the exact
``workspace_dir`` / ``backend.root_dir`` values apply overwrote. The
manifest carries no config blobs, so no credentials are copied to disk;
only the two fields apply touches are recorded and restored.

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
    # Apply writes a whole backend block when the agent had none; rollback
    # needs to know whether to restore root_dir or drop the block again.
    had_backend: bool = True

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
            "had_backend": self.had_backend,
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


def _is_single_path_segment(value: str) -> bool:
    """True when *value* is one directory name that cannot traverse upward."""
    text = (value or "").strip()
    if not text or text in {".", ".."}:
        return False
    return not any(sep in text for sep in ("/", "\\", ":"))


def _target_within_root(target: Path, root: str) -> bool:
    """Confirm the planned workspace really sits under the per-user root."""
    try:
        Path(target).resolve().relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return False
    return True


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
        # A username is used verbatim as one path segment; a value with a
        # separator or drive letter would let the target escape the root.
        if not _is_single_path_segment(username):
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
        if not _target_within_root(target_workspace, target_root):
            plan.entries.append(
                MigrationEntry(
                    agent_id=row.agent_id,
                    user_id=user_id,
                    username=username,
                    from_workspace=host_path_text(current_workspace),
                    to_workspace=host_path_text(target_workspace),
                    from_root_dir=current_root,
                    to_root_dir=target_root,
                    status=STATUS_CONFLICT,
                    detail="target_outside_user_root",
                )
            )
            continue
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
            had_backend=isinstance(config.get("backend"), dict),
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
                # No backend block existed, so it inherited the create-time
                # default. Materialize the rooted one apply needs, and keep
                # ``had_backend=False`` so rollback drops it again.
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


def load_manifest(path: str | Path) -> MigrationPlan:
    """Rebuild a :class:`MigrationPlan` from a manifest written by apply."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("manifest is not a JSON object")
    entries: list[MigrationEntry] = []
    for item in raw.get("entries") or []:
        if not isinstance(item, dict):
            continue
        entries.append(
            MigrationEntry(
                agent_id=str(item.get("agent_id") or ""),
                user_id=int(item.get("user_id") or 0),
                username=str(item.get("username") or ""),
                from_workspace=str(item.get("from_workspace") or ""),
                to_workspace=str(item.get("to_workspace") or ""),
                from_root_dir=item.get("from_root_dir"),
                to_root_dir=str(item.get("to_root_dir") or ""),
                status=str(item.get("status") or STATUS_SKIP),
                detail=str(item.get("detail") or ""),
                workspace_exists=bool(item.get("workspace_exists", True)),
                had_backend=bool(item.get("had_backend", True)),
            )
        )
    return MigrationPlan(
        entries=entries,
        per_user_root=str(raw.get("per_user_root") or ""),
        applied=bool(raw.get("applied")),
    )


def rollback_workspace_migration(services: Any, plan: MigrationPlan) -> dict[str, Any]:
    """Undo an applied plan: move each workspace back and restore its config.

    Replays only ``move`` entries. A listed source that already exists on disk
    is a conflict: rollback refuses rather than merging two trees. The manifest
    records only ``workspace_dir`` and ``backend.root_dir`` — the two fields
    apply writes — so nothing sensitive is captured.
    """
    blocked = [
        entry
        for entry in plan.moves
        if entry.from_workspace and Path(entry.from_workspace).exists()
    ]
    if blocked:
        raise ValueError(
            "source already exists, refusing to merge: "
            + ", ".join(entry.agent_id for entry in blocked)
        )
    for entry in plan.entries:
        if entry.status != STATUS_MOVE or not entry.from_workspace:
            continue
        source = Path(entry.from_workspace)
        target = Path(entry.to_workspace)
        if target.exists() and not _same_path(source, target):
            source.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(source))
            _rewrite_text_references(source, entry.to_workspace, entry.from_workspace)
        else:
            source.mkdir(parents=True, exist_ok=True)
        row = services.agent_repo.get(entry.agent_id)
        if row is None:
            continue
        config = _parse_config(row.config_json)
        config["workspace_dir"] = entry.from_workspace
        if entry.had_backend:
            backend = config.get("backend")
            if isinstance(backend, dict):
                backend = dict(backend)
                backend["root_dir"] = entry.from_root_dir or ""
                config["backend"] = backend
        else:
            config.pop("backend", None)
        services.agent_repo.update_config(
            entry.agent_id, config_json=json.dumps(config, ensure_ascii=False)
        )
    plan.applied = False
    final = write_manifest(plan, paths=services.paths, mode="rolled-back")
    return {"final_manifest": str(final), "restored": [e.as_dict() for e in plan.moves]}
