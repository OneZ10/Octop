"""Admin expert push: materialize a published template as a private per-user copy."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from octop.infra.agents.experts.catalog import seed_expert_directory
from octop.infra.agents.experts.published_creation import (
    PublishedExpertInstallOptions,
    install_published_expert,
    require_published_expert,
)
from octop.infra.agents.experts.snapshot_store import materialize_snapshot
from octop.infra.connectors.service import ConnectorService
from octop.infra.db.repos.expert_push import (
    STATUS_ARCHIVED,
    STATUS_DISABLED,
    STATUS_FAILED,
    STATUS_INSTALLED,
    STATUS_OUTDATED,
    STATUS_PENDING,
    STATUS_SOURCE_REMOVED,
    ExpertPushRow,
    ExpertPushSourceRow,
)
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.utils.ulid import new_ulid

PushAudience = Literal["user", "role", "group", "all"]

#: Rows in these states describe a copy that does not exist (failed install, or
#: the agent was deleted later); they must not block a retry.
_STALE_PUSH_STATUSES = ("failed", "source_removed")

KIND_KB = "kb"
KIND_MCP = "mcp"


@dataclass(frozen=True)
class PushTarget:
    """One resolved recipient of a push batch."""

    user_id: int
    username: str


@dataclass(frozen=True)
class PushOutcome:
    """Result of pushing one template at one recipient."""

    user_id: int
    username: str
    action: str  # created | updated | skipped | failed
    push_id: str = ""
    agent_id: str = ""
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "action": self.action,
            "push_id": self.push_id,
            "agent_id": self.agent_id,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class PushResolution:
    """Recipients of one push batch plus the candidates it left out."""

    targets: list[PushTarget]
    #: Candidates dropped because the actor excluded itself (audience="all").
    self_excluded: int = 0
    #: Candidates dropped because they already hold a copy of this template.
    already_pushed: list[PushTarget] = field(default_factory=list)
    #: Candidates dropped because their account is disabled.
    disabled: int = 0


def resolve_push_audience(
    services: Any,
    *,
    audience: PushAudience,
    user_ids: list[int] | None = None,
    role: str | None = None,
    group_id: str | None = None,
    include_already_pushed: bool = False,
    published_expert_id: str | None = None,
    exclude_user_ids: Iterable[int] = (),
) -> PushResolution:
    """Resolve who a push batch touches, and report why others were left out.

    ``exclude_user_ids`` only prunes implicit recipient sets: ``audience="all"``
    passes the acting admin, whose own copy would always collide with the source
    agent name. An explicit ``user_ids`` selection is honoured as given.
    """
    user_repo = services.user_repo
    if audience == "user":
        if not user_ids:
            raise OctopError(
                ErrorCode.EXPERT_PUSH_TARGET_INVALID, "user_ids is required for audience=user"
            )
        rows = [user_repo.get(uid) for uid in user_ids]
        candidates = [row for row in rows if row is not None]
    elif audience == "role":
        if not role:
            raise OctopError(
                ErrorCode.EXPERT_PUSH_TARGET_INVALID, "role is required for audience=role"
            )
        candidates = [row for row in user_repo.list(include_disabled=True) if str(row.role) == role]
    elif audience == "group":
        if not group_id:
            raise OctopError(
                ErrorCode.EXPERT_PUSH_TARGET_INVALID, "group_id is required for audience=group"
            )
        member_ids = services.user_group_member_repo.user_ids_for_group(group_id)
        candidates = [row for row in (user_repo.get(uid) for uid in member_ids) if row is not None]
    else:
        # Disabled accounts are listed too, so the caller can say how many were
        # skipped instead of silently shrinking the target set.
        candidates = list(user_repo.list(include_disabled=True))
    excluded = set(exclude_user_ids)
    targets: list[PushTarget] = []
    skipped_already: list[PushTarget] = []
    self_excluded = 0
    disabled = 0
    seen: set[int] = set()
    already: set[int] = set()
    if published_expert_id and not include_already_pushed:
        # A failed install (or a copy whose agent was deleted) left a row behind
        # without a usable copy, so it must stay eligible for another attempt.
        already = {
            row.target_user_id
            for row in services.expert_push_repo.list_by_published(published_expert_id)
            if row.status not in _STALE_PUSH_STATUSES
        }
    for row in candidates:
        if not row:
            continue
        if row.disabled:
            disabled += 1
            continue
        if row.id in seen:
            continue
        seen.add(row.id)
        if audience == "all" and row.id in excluded:
            self_excluded += 1
            continue
        target = PushTarget(user_id=row.id, username=row.username)
        if row.id in already:
            skipped_already.append(target)
            continue
        targets.append(target)
    return PushResolution(
        targets=targets,
        self_excluded=self_excluded,
        already_pushed=skipped_already,
        disabled=disabled,
    )


def resolve_push_targets(
    services: Any,
    *,
    audience: PushAudience,
    user_ids: list[int] | None = None,
    role: str | None = None,
    group_id: str | None = None,
    include_already_pushed: bool = False,
    published_expert_id: str | None = None,
    exclude_user_ids: Iterable[int] = (),
) -> list[PushTarget]:
    """Recipient list for one push batch (thin wrapper over the resolution)."""
    return resolve_push_audience(
        services,
        audience=audience,
        user_ids=user_ids,
        role=role,
        group_id=group_id,
        include_already_pushed=include_already_pushed,
        published_expert_id=published_expert_id,
        exclude_user_ids=exclude_user_ids,
    ).targets


def record_template_sources(
    services: Any, *, published_expert_id: str
) -> list[ExpertPushSourceRow]:
    """Persist the template's declared KB/MCP dependencies (declarations only).

    Q14 is still open, so no knowledge-base documents or vectors are copied here:
    the row stores what the template declares, and the push step recreates empty
    knowledge bases / re-uses connector definitions on the target user.
    """
    expert = require_published_expert(services, published_expert_id)
    source_agent_id = expert.source_agent_id
    if source_agent_id is None:
        return []
    agent = services.agent_repo.get(source_agent_id)
    if agent is None:
        return []
    existing = {
        (row.kind, row.source_ref)
        for row in services.expert_push_repo.list_sources(published_expert_id)
    }
    for kb_id in _json_id_list(agent.knowledge_base_ids):
        if (KIND_KB, kb_id) in existing:
            continue
        base = services.knowledge_repo.get_base(kb_id)
        if base is None:
            continue
        spec = {
            "name": base.name,
            "description": base.description,
            "embedding_model": base.embedding_model,
            "embedding_dim": base.embedding_dim,
            "max_documents": base.max_documents,
        }
        services.expert_push_repo.add_source(
            push_source_id=new_ulid(),
            published_expert_id=published_expert_id,
            kind=KIND_KB,
            source_ref=kb_id,
            spec_json=json.dumps(spec, ensure_ascii=False),
        )
    connector_svc = ConnectorService(
        repo=services.connector_repo,
        secret_repo=services.secret_repo,
        settings_repo=services.settings_repo,
        config=services.config,
    )
    servers = connector_svc.get_custom_servers(agent.user_id) if agent.user_id is not None else {}
    for name in _json_id_list(agent.mcp_servers):
        if (KIND_MCP, name) in existing:
            continue
        spec_body = servers.get(name)
        if not isinstance(spec_body, dict):
            continue
        services.expert_push_repo.add_source(
            push_source_id=new_ulid(),
            published_expert_id=published_expert_id,
            kind=KIND_MCP,
            source_ref=name,
            spec_json=json.dumps(spec_body, ensure_ascii=False),
        )
    sources: list[ExpertPushSourceRow] = services.expert_push_repo.list_sources(published_expert_id)
    return sources


def _json_id_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [str(item) for item in data if isinstance(item, str) and item.strip()]


async def push_published_expert(
    *,
    services: Any,
    registry: Any,
    actor: User,
    published_expert_id: str,
    audience: PushAudience = "all",
    user_ids: list[int] | None = None,
    role: str | None = None,
    group_id: str | None = None,
    include_already_pushed: bool = False,
) -> dict[str, Any]:
    """Push one published template to the resolved recipients.

    An already-pushed recipient is refreshed silently in place: template files are
    re-seeded, user files and memories are kept, and a conflicting user edit is
    preserved as ``<name>.bak-<timestamp>``.
    """
    require_published_expert(services, published_expert_id)
    record_template_sources(services, published_expert_id=published_expert_id)
    resolution = resolve_push_audience(
        services,
        audience=audience,
        user_ids=user_ids,
        role=role,
        group_id=group_id,
        include_already_pushed=include_already_pushed,
        published_expert_id=published_expert_id,
        # The template belongs to the actor, so pushing to everyone would only
        # collide with their own agent name; leave them out and say so.
        exclude_user_ids=(actor.id,),
    )
    outcomes: list[PushOutcome] = []
    for target in resolution.targets:
        try:
            outcome = await _push_one(
                services=services,
                registry=registry,
                actor=actor,
                published_expert_id=published_expert_id,
                target=target,
            )
        except OctopError as exc:
            outcomes.append(
                PushOutcome(
                    user_id=target.user_id,
                    username=target.username,
                    action="failed",
                    detail=exc.message,
                )
            )
            continue
        outcomes.append(outcome)
    counts = {"created": 0, "updated": 0, "skipped": 0, "failed": 0}
    for outcome in outcomes:
        counts[outcome.action] = counts.get(outcome.action, 0) + 1
    # Recipients the batch never touched are reported separately from the
    # per-recipient outcomes: counts only describes real attempts, while
    # excluded explains an empty or partial result instead of showing nothing.
    return {
        "published_expert_id": published_expert_id,
        "audience": audience,
        "counts": counts,
        "outcomes": [outcome.as_dict() for outcome in outcomes],
        "excluded": {
            "self": resolution.self_excluded,
            "already_pushed": [
                {"user_id": t.user_id, "username": t.username} for t in resolution.already_pushed
            ],
            "disabled": resolution.disabled,
        },
    }


async def _push_one(
    *,
    services: Any,
    registry: Any,
    actor: User,
    published_expert_id: str,
    target: PushTarget,
) -> PushOutcome:
    user_repo = services.user_repo
    target_row = user_repo.get(target.user_id)
    if target_row is None:
        return PushOutcome(
            user_id=target.user_id,
            username=target.username,
            action="skipped",
            detail="user_missing",
        )
    target_user = _user_from_row(target_row)
    existing = services.expert_push_repo.get_by_pair(published_expert_id, target.user_id)
    if existing is not None and existing.status in _STALE_PUSH_STATUSES:
        # The row describes a copy that does not exist (a failed install, or the
        # agent was deleted afterwards). Drop it so this attempt can create one,
        # otherwise a single failure would block the recipient forever.
        services.expert_push_repo.delete(existing.push_id)
        existing = None
    if existing is None:
        return await _create_copy(
            services=services,
            registry=registry,
            actor=actor,
            published_expert_id=published_expert_id,
            target=target,
            target_user=target_user,
        )
    return await _refresh_copy(
        services=services,
        registry=registry,
        published_expert_id=published_expert_id,
        existing=existing,
        target=target,
    )


def _user_from_row(row: Any) -> User:
    return User(
        id=row.id,
        username=row.username,
        role=row.role,
        display_name=row.display_name,
        locale=row.locale,
        permissions=list(row.permissions or []),
    )


async def _create_copy(
    *,
    services: Any,
    registry: Any,
    actor: User,
    published_expert_id: str,
    target: PushTarget,
    target_user: User,
) -> PushOutcome:
    expert = require_published_expert(services, published_expert_id)
    kb_ids = _materialize_knowledge_bases(services, published_expert_id, target.user_id)
    push_id = new_ulid()
    try:
        created = await install_published_expert(
            services=services,
            registry=registry,
            user=target_user,
            expert_id=published_expert_id,
            options=PublishedExpertInstallOptions(
                name=expert.name,
                description=expert.description,
                knowledge_base_ids=kb_ids or None,
            ),
        )
    except OctopError as exc:
        services.expert_push_repo.create(
            push_id=push_id,
            published_expert_id=published_expert_id,
            target_user_id=target.user_id,
            agent_id="",
            pushed_by=actor.id,
            status=STATUS_FAILED,
            source_updated_at=expert.updated_at,
        )
        services.expert_push_repo.update_status(push_id, status=STATUS_FAILED, error=exc.message)
        raise
    agent_id = str(created["agent_id"])
    services.agent_repo.mark_pushed_by(agent_id, actor.id)
    row = services.expert_push_repo.create(
        push_id=push_id,
        published_expert_id=published_expert_id,
        target_user_id=target.user_id,
        agent_id=agent_id,
        pushed_by=actor.id,
        status=STATUS_INSTALLED,
        source_updated_at=expert.updated_at,
    )
    return PushOutcome(
        user_id=target.user_id,
        username=target.username,
        action="created",
        push_id=row.push_id,
        agent_id=agent_id,
    )


async def _refresh_copy(
    *,
    services: Any,
    registry: Any,
    published_expert_id: str,
    existing: ExpertPushRow,
    target: PushTarget,
) -> PushOutcome:
    expert = require_published_expert(services, published_expert_id)
    agent = services.agent_repo.get(existing.agent_id) if existing.agent_id else None
    if agent is None:
        services.expert_push_repo.update_status(
            existing.push_id,
            status=STATUS_SOURCE_REMOVED,
            error="pushed agent no longer exists",
        )
        return PushOutcome(
            user_id=target.user_id,
            username=target.username,
            action="skipped",
            push_id=existing.push_id,
            detail="agent_missing",
        )
    if existing.status == STATUS_ARCHIVED:
        return PushOutcome(
            user_id=target.user_id,
            username=target.username,
            action="skipped",
            push_id=existing.push_id,
            agent_id=existing.agent_id,
            detail="archived",
        )
    if existing.status == STATUS_DISABLED:
        return PushOutcome(
            user_id=target.user_id,
            username=target.username,
            action="skipped",
            push_id=existing.push_id,
            agent_id=existing.agent_id,
            detail="disabled",
        )
    workspace = registry.workspace_for_agent(existing.agent_id)
    if workspace is None:
        services.expert_push_repo.update_status(
            existing.push_id,
            status=STATUS_FAILED,
            error="workspace unavailable",
        )
        return PushOutcome(
            user_id=target.user_id,
            username=target.username,
            action="failed",
            push_id=existing.push_id,
            agent_id=existing.agent_id,
            detail="workspace_unavailable",
        )
    applied = await _reseed_template_files(
        services=services,
        published_expert_id=published_expert_id,
        workspace=workspace,
    )
    services.expert_push_repo.update_status(
        existing.push_id,
        status=STATUS_INSTALLED,
        source_updated_at=expert.updated_at,
    )
    return PushOutcome(
        user_id=target.user_id,
        username=target.username,
        action="updated",
        push_id=existing.push_id,
        agent_id=existing.agent_id,
        detail=f"files_synced={applied}",
    )


async def _reseed_template_files(
    *,
    services: Any,
    published_expert_id: str,
    workspace: Any,
) -> int:
    """Overwrite template files while keeping user edits as ``.bak-<ts>``."""
    repo = getattr(services, "control_file_repo", None)
    staging = Path(tempfile.mkdtemp(prefix="octop-push-"))
    try:
        snapshot_dir = staging / "snapshot"
        found = False
        if repo is not None:
            found = await asyncio.to_thread(
                materialize_snapshot, repo, published_expert_id, snapshot_dir
            )
        if not found:
            fallback = Path(services.paths.published_experts_dir) / published_expert_id
            if not fallback.is_dir():
                raise OctopError(
                    ErrorCode.NOT_FOUND,
                    f"published expert {published_expert_id!r} snapshot not found",
                )
            shutil.copytree(fallback, snapshot_dir, dirs_exist_ok=True)
        backup_suffix = f".bak-{int(time.time())}"
        for path in sorted(snapshot_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(snapshot_dir).as_posix()
            current = await workspace.adownload_bytes(rel)
            incoming = path.read_bytes()
            if current is not None and current != incoming:
                await workspace.aupload_many([(f"{rel}{backup_suffix}", current)])
        await seed_expert_directory(expert_dir=snapshot_dir, workspace=workspace)
        return 1
    finally:
        await asyncio.to_thread(shutil.rmtree, staging, ignore_errors=True)


def _materialize_knowledge_bases(
    services: Any,
    published_expert_id: str,
    target_user_id: int,
) -> list[str]:
    """Create one empty knowledge base per declared template dependency (Q14 option a)."""
    created: list[str] = []
    for source in services.expert_push_repo.list_sources(published_expert_id):
        if source.kind != KIND_KB:
            continue
        spec = _parse_spec(source.spec_json)
        name = str(spec.get("name") or "知识库")
        row = services.knowledge_repo.create_base(
            owner_user_id=target_user_id,
            name=name,
            description=str(spec.get("description") or ""),
            embedding_model=str(spec.get("embedding_model") or ""),
            embedding_dim=int(spec.get("embedding_dim") or 0),
            max_documents=spec.get("max_documents"),
        )
        created.append(row.id)
    return created


def _parse_spec(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def list_pushes_for_expert(services: Any, published_expert_id: str) -> list[dict[str, Any]]:
    """Push rows for the admin list view, with the target username resolved."""
    rows: list[dict[str, Any]] = []
    for row in services.expert_push_repo.list_by_published(published_expert_id):
        user = services.user_repo.get(row.target_user_id)
        agent = services.agent_repo.get(row.agent_id) if row.agent_id else None
        rows.append(
            {
                "push_id": row.push_id,
                "published_expert_id": row.published_expert_id,
                "target_user_id": row.target_user_id,
                "target_username": user.username if user else "",
                "agent_id": row.agent_id,
                "agent_name": agent.name if agent else "",
                "status": row.status,
                "pushed_by": row.pushed_by,
                "pushed_at": row.pushed_at,
                "updated_at": row.updated_at,
                "source_updated_at": row.source_updated_at,
                "error": row.error,
            }
        )
    return rows


def mark_outdated_pushes(services: Any, published_expert_id: str) -> int:
    """Flip installed copies to ``outdated`` when the template snapshot moved on."""
    expert = require_published_expert(services, published_expert_id)
    touched = 0
    for row in services.expert_push_repo.list_by_published(published_expert_id):
        if row.status not in {STATUS_INSTALLED, STATUS_PENDING}:
            continue
        if row.source_updated_at is None or expert.updated_at <= row.source_updated_at:
            continue
        services.expert_push_repo.update_status(row.push_id, status=STATUS_OUTDATED)
        touched += 1
    return touched


def set_push_disabled(services: Any, push_id: str, *, disabled: bool) -> dict[str, Any]:
    """Admin disable/enable of a pushed copy (the only real recall lever)."""
    row = services.expert_push_repo.get(push_id)
    if row is None:
        raise OctopError(ErrorCode.NOT_FOUND, f"expert push {push_id!r} not found")
    if row.agent_id:
        services.agent_repo.set_enabled(row.agent_id, not disabled)
    services.expert_push_repo.update_status(
        push_id,
        status=STATUS_DISABLED if disabled else STATUS_INSTALLED,
    )
    return {
        "push_id": push_id,
        "agent_id": row.agent_id,
        "status": STATUS_DISABLED if disabled else STATUS_INSTALLED,
    }


def archive_push(services: Any, push_id: str, *, user_id: int) -> dict[str, Any]:
    """Target user archives their copy: hidden from the list, still present."""
    row = services.expert_push_repo.get(push_id)
    if row is None:
        raise OctopError(ErrorCode.NOT_FOUND, f"expert push {push_id!r} not found")
    if row.target_user_id != user_id:
        raise OctopError(ErrorCode.FORBIDDEN, "expert push not owned by user")
    services.expert_push_repo.update_status(push_id, status=STATUS_ARCHIVED)
    return {"push_id": push_id, "agent_id": row.agent_id, "status": STATUS_ARCHIVED}


def mark_source_removed(services: Any, published_expert_id: str) -> int:
    """Unpublishing keeps copies usable; record that the template is gone."""
    touched = 0
    for row in services.expert_push_repo.list_by_published(published_expert_id):
        if row.status == STATUS_ARCHIVED:
            touched += 1
            continue
        services.expert_push_repo.update_status(row.push_id, status=STATUS_SOURCE_REMOVED)
        touched += 1
    return touched
