# Agent Note: onemind-authoring-permissions-opt-in

Status: implemented

## Problem

The default permission set for ordinary accounts was derived by sweeping every assignable permission in the settings/nav/onemind categories (src/octop/infra/users/permissions.py BASELINE_PERMISSIONS). That sweep made expert authoring and the six personalization tabs product defaults, so every new account — and every non-admin role touched by the historical backfills in migrate.py — could open 专家 and 个性化, and the 智能问答/对话 rails offered 创建专家 buttons to accounts the OneMind portal is meant to keep narrow. The OneMind user template (01JQ0NEM1ND000000000000000) had the same keys stored, so changing the constant alone would not have fixed existing accounts. Requirement 4 of the five OneMind UX fixes asked for those menus and create entries to disappear for ordinary users.

## Decision

BASELINE_PERMISSIONS is now an explicit whitelist, not a category sweep: tasks, token_usage, onemind_qa/write/review/analysis, channels, connector_enabled/builtin/custom, skill_packages, knowledge_bases, bridge. "experts" and the eight personalization keys (skills, skill_builtin, skill_market, subagents, tools, agent_plugins, mbti, memory) are absent — expert authoring is opt-in, granted per role from Admin > Roles.

migrate.py runs three coordinated helpers on the resident repair chain: _grant_default_nav_permissions now uses _NAV_PAGE_PERMISSIONS = ("tasks", "token_usage") (experts removed so the backfill cannot re-grant what the revoke removes); _grant_personalization_tab_permissions is dropped from run_migrations entirely; and a new _revoke_permission_keys_once / _revoke_expert_and_personalization_permissions pair removes _REVOKED_AUTHORING_PERMISSIONS from stored rows. The revoke is one-shot behind the settings flag revoked_expert_and_personalization_permissions, skips empty permission lists (which mean "all"), and is scoped to the two built-in templates only: users with role IN ('user', ONEMIND_DEFAULT_ROLE_ID) and user_role rows with those ids. Admin accounts and any custom role an administrator populated deliberately keep their keys — the migration is about defaults, not about overruling an operator.

On the frontend, every "create expert" entry is gated on the experts permission through navAllowed(user, "experts"): ChatNavCreateButton and ChatNavScopeEmpty in ChatNavScopeTabs.tsx, both buttons in AgentNotReadyScreen.tsx, the goToExperts link in SessionList.tsx, and the empty-state button in Agent/Personalization/index.tsx. An unresolved user (null, still loading) keeps the entry so the first paint does not flicker and provider-less component tests still render; only a known user without the key hides it. Sidebar and route guards already followed NAV_PERMISSIONS, so removing the keys hides the menus themselves without extra code.
## Alternatives considered

**Keep the category sweep and only revoke at runtime.** Rejected: it leaves the definition inverted — new accounts would keep being seeded with authoring keys at creation and then have them stripped afterwards, so the constant would keep lying about intent and any code path that reads BASELINE before the revoke runs would still produce the wrong grant.

**Scope the revoke to every non-admin role** (the shape the old grant used, skip_where role <> 'admin'). Rejected: an administrator may have deliberately granted 专家 to a custom role; a default-value migration must not silently take that away. Only the two built-in templates are defaults.

**Hard-code the visible agent ids in list_agents instead of making the rows shared.** Rejected for the sibling part of this change: a by-id allow-list splits shared semantics into two judgement paths. qa-chat/bi-chat are now marked is_shared=1 by an idempotent migration so the existing list_shared + group_visibility_sql path does the work.
## Consequences

Existing databases converge on the next boot: the revoke rewrites the user and OneMind role templates and any account currently carrying them (the two seeded OneMind accounts went from 17 keys to 7). Accounts created before the deploy that were explicitly holding experts outside those templates are untouched, so a mixed fleet can briefly show 专家 to some non-admin accounts — the intended opt-in state, not a bug. The OneMind template now has the smallest set of any built-in role; anything it needs later must be added to the whitelist explicitly instead of arriving by category. The nav backfill's flag granted_nav_page_permissions still exists, so databases that already ran it keep whatever it granted; only the revoke removes experts from them. Coverage: tests/unit/users/test_permissions.py pins the whitelist, tests/unit/db/test_nav_permission_backfill.py pins the narrowed nav set, tests/unit/db/test_onemind_defaults.py pins the revoke (built-in only, one-shot, custom role and admin preserved) and the shared-agent marking.

