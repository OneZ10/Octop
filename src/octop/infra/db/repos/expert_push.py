"""Expert push records and their declarative template dependencies."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts

STATUS_PENDING = "pending"
STATUS_INSTALLED = "installed"
STATUS_OUTDATED = "outdated"
STATUS_UPDATING = "updating"
STATUS_FAILED = "failed"
STATUS_DISABLED = "disabled"
STATUS_ARCHIVED = "archived"
STATUS_SOURCE_REMOVED = "source_removed"

ACTIVE_STATUSES = (
    STATUS_PENDING,
    STATUS_INSTALLED,
    STATUS_OUTDATED,
    STATUS_UPDATING,
    STATUS_FAILED,
    STATUS_DISABLED,
)


@dataclass(frozen=True)
class ExpertPushRow:
    """One row from ``expert_push``."""

    id: int
    push_id: str
    published_expert_id: str
    target_user_id: int
    agent_id: str
    status: str
    pushed_by: int
    pushed_at: int
    updated_at: int
    source_updated_at: int | None = None
    error: str | None = None

    @classmethod
    def from_row(cls, r: DbRow) -> ExpertPushRow:
        return cls(
            id=int(r["id"]),
            push_id=str(r["push_id"]),
            published_expert_id=str(r["published_expert_id"]),
            target_user_id=int(r["target_user_id"]),
            agent_id=str(r["agent_id"]),
            status=str(r["status"] or STATUS_PENDING),
            pushed_by=int(r["pushed_by"]),
            pushed_at=int(r["pushed_at"]),
            updated_at=int(r["updated_at"]),
            source_updated_at=(
                int(r["source_updated_at"]) if r["source_updated_at"] is not None else None
            ),
            error=str(r["error"]) if r["error"] else None,
        )


@dataclass(frozen=True)
class ExpertPushSourceRow:
    """One declarative dependency (kb / mcp) of a pushed template."""

    id: int
    push_source_id: str
    published_expert_id: str
    kind: str
    source_ref: str
    spec_json: str
    created_at: int

    @classmethod
    def from_row(cls, r: DbRow) -> ExpertPushSourceRow:
        return cls(
            id=int(r["id"]),
            push_source_id=str(r["push_source_id"]),
            published_expert_id=str(r["published_expert_id"]),
            kind=str(r["kind"]),
            source_ref=str(r["source_ref"]),
            spec_json=str(r["spec_json"]),
            created_at=int(r["created_at"]),
        )


class ExpertPushRepo:
    """Data-access object for ``expert_push`` and ``expert_push_source``."""

    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def create(
        self,
        *,
        push_id: str,
        published_expert_id: str,
        target_user_id: int,
        agent_id: str,
        pushed_by: int,
        status: str = STATUS_PENDING,
        source_updated_at: int | None = None,
    ) -> ExpertPushRow:
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO expert_push(push_id, published_expert_id, target_user_id, "
                "agent_id, status, pushed_by, pushed_at, updated_at, source_updated_at, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    push_id,
                    published_expert_id,
                    target_user_id,
                    agent_id,
                    status,
                    pushed_by,
                    ts,
                    ts,
                    source_updated_at,
                ),
            )
        row = self.get(push_id)
        assert row is not None
        return row

    def get(self, push_id: str) -> ExpertPushRow | None:
        with self._db.connect() as conn:
            r = conn.execute("SELECT * FROM expert_push WHERE push_id = ?", (push_id,)).fetchone()
        return ExpertPushRow.from_row(r) if r else None

    def get_by_pair(self, published_expert_id: str, target_user_id: int) -> ExpertPushRow | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT * FROM expert_push WHERE published_expert_id = ? AND target_user_id = ?",
                (published_expert_id, target_user_id),
            ).fetchone()
        return ExpertPushRow.from_row(r) if r else None

    def list_by_published(self, published_expert_id: str) -> list[ExpertPushRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM expert_push WHERE published_expert_id = ? ORDER BY id ASC",
                (published_expert_id,),
            ).fetchall()
        return map_rows(rows, ExpertPushRow)

    def list_by_target(self, target_user_id: int) -> list[ExpertPushRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM expert_push WHERE target_user_id = ? ORDER BY id ASC",
                (target_user_id,),
            ).fetchall()
        return map_rows(rows, ExpertPushRow)

    def list_all(self) -> list[ExpertPushRow]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM expert_push ORDER BY id ASC").fetchall()
        return map_rows(rows, ExpertPushRow)

    def update_status(
        self,
        push_id: str,
        *,
        status: str,
        error: str | None = None,
        agent_id: str | None = None,
        source_updated_at: int | None = None,
    ) -> None:
        clauses = ["status = ?", "updated_at = ?", "error = ?"]
        params: list[object] = [status, now_ts(), error]
        if agent_id is not None:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        if source_updated_at is not None:
            clauses.append("source_updated_at = ?")
            params.append(source_updated_at)
        params.append(push_id)
        assignments = ", ".join(clauses)
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE expert_push SET " + assignments + " WHERE push_id = ?",
                params,
            )

    def delete(self, push_id: str) -> None:
        """Drop one push record (used when its copy never materialised)."""
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM expert_push WHERE push_id = ?", (push_id,))

    def delete_by_published(self, published_expert_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM expert_push WHERE published_expert_id = ?",
                (published_expert_id,),
            )

    def delete_for_target(self, target_user_id: int) -> None:
        """Remove push records received by a user (account deletion cascade).

        The ``expert_push.target_user_id`` foreign key (migration 027) has no
        ``ON DELETE CASCADE``, so the rows must go before the user row.
        """
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM expert_push WHERE target_user_id = ?", (target_user_id,))

    def add_source(
        self,
        *,
        push_source_id: str,
        published_expert_id: str,
        kind: str,
        source_ref: str,
        spec_json: str,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO expert_push_source(push_source_id, "
                "published_expert_id, kind, source_ref, spec_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (push_source_id, published_expert_id, kind, source_ref, spec_json, now_ts()),
            )

    def list_sources(self, published_expert_id: str) -> list[ExpertPushSourceRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM expert_push_source WHERE published_expert_id = ? ORDER BY id ASC",
                (published_expert_id,),
            ).fetchall()
        return map_rows(rows, ExpertPushSourceRow)

    def delete_sources(self, published_expert_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM expert_push_source WHERE published_expert_id = ?",
                (published_expert_id,),
            )


def parse_spec_json(raw: str) -> dict[str, Any]:
    """Decode a stored dependency spec; malformed rows degrade to an empty dict."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}
