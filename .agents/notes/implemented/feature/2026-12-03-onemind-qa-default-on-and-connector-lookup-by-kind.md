# Agent Note: onemind-qa-default-on-and-connector-lookup-by-kind

Status: implemented

## Problem

OneMind 的「知识库问答」「智能问数」是产品级固定入口，但它在两层上被当成了可选/私有能力：权限上 onemind_qa/write/review/analysis 只属于「OneMind 用户」模板，管理员按后台默认（role=user）建出来的号既看不到四个菜单也调不通接口；连接器上 _resolve_creds 依赖实例的 owner/shared/分组可见性，管理员配好的 kbflow/chatbi 实例一旦不属于当前用户或分组不可见，普通用户就拿到 404。用户要求：四菜单并入默认 user 模板，且「智能问答」下的两个入口默认接平台连接器，不与「专家是否勾选连接器」「连接器是否共享」关联，菜单对所有用户可用。

## Decision

权限层：`src/octop/infra/users/permissions.py` 的 BASELINE_PERMISSIONS 推导式 category 集合由 {"settings","nav"} 扩为 {"settings","nav","onemind"}，四个 onemind 权限因此进入所有非 admin 用户的默认权限面；PERMISSIONS 里的 onemind 段落注释改为 default-on like the nav pages。存量账号与自定义角色模板由 `src/octop/infra/db/migrate.py` 的 `_grant_onemind_permissions(db)`（包装通用 `_grant_permission_keys_once`，flag `granted_onemind_permissions`）在 run_migrations 常驻修复链里一次性回填，紧跟 _grant_bridge_permission 之后。回填只跑一次是刻意的：管理员事后手动收回某个权限不会被下一次重启又加回来。

连接器层：`src/octop/infra/connectors/service.py` 新增模块级 `list_kind_connector_instances(repo, kind, *, active_only, with_credentials)` 与 `ConnectorService.list_kind_instances(kind, ...)`，底层是现成的 `repo.list_by_kind(kind)`（无任何 owner/shared/分组过滤）。`src/octop/api/routers/onemind_chat.py` 的 `_resolve_creds` 改为「自有实例优先 + 该 kind 的任意 active 且有凭据实例兜底」，按 instance_id 去重；两者都没有仍抛 NOT_FOUND 404。

前端：`dashboard/src/pages/OneMind/Qa/index.tsx` 删掉基于 `connectorsApi.listInstances()` 的 has_credentials 探测与 onemind.notConfigured 告警条——那个探测只反映「当前用户可见的实例」，在新语义下必然误报；真正的未配置由流接口 404 表达。

边界（明确不做）：没有把 onemind 四权限塞进 admin 之外的某个专用模板就了事——那是这个 bug 的成因；没有给 `list_user_connector_instances`/`list_visible_connector_instances` 改语义，`/connectors` 这类「我的连接器」列表仍是 owner-only 与可见性过滤；`list_kind_instances` 的 docstring 明确它是给产品级单一平台连接器用的，普通连接器选择器必须继续用 list_visible_connector_instances，避免这个无条件查询被误用到用户可见列表。
## Alternatives considered

**沿用上一条决策（shared 实例 + 分组可见性）**：即 2026-12-03-onemind-chat-shared-connector-visibility.md 的做法。它解决了「管理员实例 shared=1 时普通用户 404」，但仍把产品入口绑在连接器的共享开关与分组授权上，管理员把实例改回私有或调整分组就会再次 404，与「该菜单所有用户都能调用」的需求不符，故本轮升级为按 kind 查找并交叉引用该笔记。

**在 404 时回落到 admin 用户 ID 的实例**：等于硬编码特权回退，绕过一切可见性规则，安全边界不可接受。

**让前端在建号时默认选「OneMind 用户」模板**：只改了新建路径、改不了既有账号，而且会把 OneMind 权限强加给所有客户的所有新号，越权。

**保留前端「未配置」告警条，改为调用管理员视角的接口**：需要新增一个越权读取他人连接器状态的 API，仅为一条提示语，收益与攻击面不成比例；未配置本来就是运维侧事实，交给流接口报错即可。
## Consequences

代价：`onemind_qa` 等四项现在是所有普通账号的默认权限，任何客户部署都会看到 OneMind 四个菜单（即使没有配置平台连接器，点进去会在流式请求上收到 404）；这是用户明确要求的产品默认，但它确实扩大了默认权限面，未来若要按客户开关需要另加配置而非改 BASELINE。回填是一次性的，管理员事后收回不会自动回来。

收益：普通账号开箱即用——新建用户（role=user）无需手选模板即可看到并调用智能问答/智能编写/智能审核/智能分析；管理员配好的 kbflow/chatbi 实例对全站生效，不再受 shared 开关与分组授权影响，也就不会再出现「admin 能跑、普通用户 404」。

验证坐标：commit 7c47cf21（feature/custom-integration 与 main 同 SHA，已推 OneZ10/Octop）；定向 pytest tests/unit/{users/test_permissions.py,db/test_user_role.py,api/test_onemind_chat.py,api/test_onemind_threads.py} = 36 passed；tests/unit/{db,users,api,connectors,i18n} = 1246 passed / 20 skipped；make lint、make typecheck（748 files）、dashboard npx tsc -b / prettier / eslint 全过；部署重启后新建 role=user 临时账号（id=6）登录，kbflow 与 chatbi stream 均 HTTP 200 且有流式正文，验证后已删除该账号。

