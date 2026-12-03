"""Expert authoring / personalization are opt-in; OneMind experts are shared."""

from __future__ import annotations

import json
from pathlib import Path

from octop.infra.auth.sso.providers.onemind import ONEMIND_DEFAULT_ROLE_ID
from octop.infra.db.migrate import (
    _REVOKED_AUTHORING_PERMISSIONS,
    _REVOKED_AUTHORING_PERMISSIONS_FLAG,
    _ensure_onemind_shared_agents,
    _revoke_expert_and_personalization_permissions,
    run_migrations,
)
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.user_roles import UserRoleRepo


def _perms(pool: SqlitePool, sql: str, params: tuple[object, ...]) -> list[str]:
    with pool.connect() as conn:
        raw = conn.execute(sql, params).fetchone()[0]
    parsed = json.loads(raw)
    assert isinstance(parsed, list)
    return [str(item) for item in parsed]


def _legacy() -> str:
    return json.dumps(
        [
            "tasks",
            "token_usage",
            "experts",
            "skills",
            "subagents",
            "tools",
            "agent_plugins",
            "mbti",
            "memory",
            "bridge",
        ]
    )


def test_authoring_permissions_are_revoked_from_builtin_roles_once(
    tmp_path: Path,
) -> None:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    with pool.transaction() as conn:
        conn.execute(
            "DELETE FROM settings WHERE key = ?",
            (_REVOKED_AUTHORING_PERMISSIONS_FLAG,),
        )
        conn.execute(
            "UPDATE user_role SET permissions = ? WHERE user_role_id = 'user'",
            (_legacy(),),
        )
        conn.execute(
            "UPDATE user_role SET permissions = ? WHERE user_role_id = ?",
            (_legacy(), ONEMIND_DEFAULT_ROLE_ID),
        )
        conn.execute(
            "INSERT INTO user_role("
            "user_role_id, user_role_name, permissions, policies, created_at, updated_at"
            ") VALUES ('c_custom', 'Custom', ?, '[]', 0, 0)",
            (_legacy(),),
        )
        conn.execute(
            "INSERT INTO users(username, password_hash, role, permissions, created_at) "
            "VALUES ('bob', 'x', 'user', ?, 1)",
            (_legacy(),),
        )
        conn.execute(
            "INSERT INTO users(username, password_hash, role, permissions, created_at) "
            "VALUES ('root', 'x', 'admin', '[]', 1)",
        )

    _revoke_expert_and_personalization_permissions(pool)

    role = UserRoleRepo(pool).get("user")
    assert role is not None
    for key in _REVOKED_AUTHORING_PERMISSIONS:
        assert key not in role.permissions
    assert {"tasks", "token_usage", "bridge"} <= set(role.permissions)

    onemind = UserRoleRepo(pool).get(ONEMIND_DEFAULT_ROLE_ID)
    assert onemind is not None
    for key in _REVOKED_AUTHORING_PERMISSIONS:
        assert key not in onemind.permissions

    bob = _perms(pool, "SELECT permissions FROM users WHERE username = ?", ("bob",))
    for key in _REVOKED_AUTHORING_PERMISSIONS:
        assert key not in bob

    # A custom template an admin populated deliberately keeps its keys, and an
    # admin account is never rewritten.
    custom = _perms(
        pool,
        "SELECT permissions FROM user_role WHERE user_role_id = ?",
        ("c_custom",),
    )
    assert "experts" in custom and "skills" in custom
    root = _perms(pool, "SELECT permissions FROM users WHERE username = ?", ("root",))
    assert root == []

    # One-shot: a later re-grant sticks.
    with pool.transaction() as conn:
        conn.execute(
            "UPDATE user_role SET permissions = ? WHERE user_role_id = 'user'",
            (_legacy(),),
        )
    _revoke_expert_and_personalization_permissions(pool)
    again = UserRoleRepo(pool).get("user")
    assert again is not None
    assert "experts" in again.permissions


def test_onemind_experts_are_shared_with_every_account(tmp_path: Path) -> None:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    # ``agents`` is a runtime table: a migrated database has no rows yet, and
    # ``agents.user_id`` references ``users.id``, so seed the owning account.
    with pool.transaction() as conn:
        conn.execute(
            "INSERT INTO users(id, username, password_hash, role, created_at) "
            "VALUES (1, 'owner', 'x', 'admin', 0)"
        )
        for agent_id in ("qa-chat", "bi-chat"):
            conn.execute(
                "INSERT INTO agents(agent_id, user_id, name, enabled, is_shared, "
                "created_at, updated_at) VALUES (?, 1, ?, 1, 0, 0, 0)",
                (agent_id, agent_id),
            )
        conn.execute(
            "INSERT INTO agents(agent_id, user_id, name, enabled, is_shared, "
            "created_at, updated_at) VALUES ('main', 1, 'main', 1, 0, 0, 0)"
        )

    _ensure_onemind_shared_agents(pool)

    with pool.connect() as conn:
        rows = conn.execute(
            "SELECT agent_id, is_shared FROM agents "
            "WHERE agent_id IN ('qa-chat', 'bi-chat') ORDER BY agent_id"
        ).fetchall()
    assert [(row[0], row[1]) for row in rows] == [("bi-chat", 1), ("qa-chat", 1)]

    # Idempotent.
    _ensure_onemind_shared_agents(pool)
