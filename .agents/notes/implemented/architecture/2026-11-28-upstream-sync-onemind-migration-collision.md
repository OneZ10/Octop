# Agent Note: upstream-sync-onemind-migration-collision

Status: implemented

## Problem

The fork shipped its OneMind role seed as migrations/026_onemind_sso.{sql,pg.sql}. Upstream 1.0.3b8 then shipped 025_user_mfa and 026_invite_redemptions, so after syncing, _discover() raises Duplicate migration version 026 at boot and every install stops starting.

## Decision

The fork's 026_onemind_sso pair is deleted (git rm) and the seed moves into migrate._ensure_onemind_role_schema(db), called from run_migrations' always-repair chain right after _ensure_user_role_schema. It lazy-imports ONEMIND_DEFAULT_ROLE_ID and ONEMIND_MENU_PERMISSIONS from octop.infra.auth.sso.providers.onemind, inserts the four-menu "OneMind 用户" role only when that user_role_id is absent, and never rewrites an existing row, so operator edits to name/description survive. _schema_version keeps whatever upstream 026 recorded (26): the fork no longer owns a version number, and the 15 existing `== 26` assertions plus the backup version check stay valid. Databases that recorded 26 without the upstream tables converge through the pre-existing _ensure_user_mfa_schema / _ensure_invite_redemptions_schema repairs; tests/unit/db/test_onemind_role_seed.py asserts the schema snapshot of such a database equals a fresh install's. New fork-side schema work must not reuse an upstream migration number: the numbered pair is canonical DDL, and seeding rows belongs in idempotent helpers.
## Alternatives considered

**Renumber the fork migration to 027.** It is the obvious DDL-preserving move, but it needs the SQL pair kept in lockstep with upstream's next number, rewrites 15 `== 26` version assertions plus the backup version assertion, and still cannot help an install already sitting at 26: the watermark is an applied-migration marker, so 027 would run on top of a database that skipped 025/026. **A reconcile helper that rewinds _schema_version to 24 and replays 025/026 when users.mfa_version is missing.** Tried, then reverted: _ensure_user_mfa_schema runs on every boot and adds mfa_version regardless of version, so the marker disappears before it can be read; and once the repair chain is accounted for, the simulated fork-v26 database and a fresh install have identical tables, columns and indexes, so the replay buys nothing.
## Consequences

The OneMind role is now imperative, idempotent repair-pass state rather than migration DDL, so it is created on every boot for any database missing it (including brand-new ones) instead of exactly once. The fork gains no migration numbers of its own, which keeps future upstream syncs conflict-free at the DDL level, but means fork-owned schema changes must either fold into an upstream-unreleased number or live in a helper with its own test. Verified locally on SQLite and PostgreSQL (4/4 in tests/unit/db/test_onemind_role_seed.py) and on the deployed PostgreSQL instance (version 26, users.mfa_version present, OneMind role present).

## Verification

Commit 8a7b6a95 is the merge itself; bfd4d790 restores three sidebar fallback strings that had been stored as GBK mojibake, and 37a3ad41 aligns three upstream tests with fork reality (connector catalog tail, the onemind OAuth kind, and the GITHUB_REPOSITORY-derived download base). PR #5 (release/1.0.3b8-sync into main, https://github.com/OneZ10/Octop/pull/5) ran the full CI suite green on Linux and Windows, including 6030+ passed backend tests, and merged as 37a3ad41; local main, origin main and feature/custom-integration all point at it. CodeQL reports 13 path-injection alerts because a 674-file merge counts as changed code — they are pre-existing upstream paths, not new logic from this sync. The deployment checkout at E:/桌面/监理源文件/Octop runs bfd4d790 plus test-only commits (uv sync installed octop 1.0.3b8, gateway 1.0.5, harness 1.0.13, memory 1.0.7; dashboard entry index.BoxnICBQ.js), health 200, PostgreSQL schema version 26 with users.mfa_version and the OneMind role present, and the OneMind role seed reproduces on a fresh install.

