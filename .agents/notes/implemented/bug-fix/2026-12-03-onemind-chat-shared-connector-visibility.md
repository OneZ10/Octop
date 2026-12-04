# Agent Note: onemind-chat-shared-connector-visibility

Status: implemented

## Problem

普通用户（非连接器 owner）打开 OneMind 的「知识库问答」/「智能问数」页面时，POST /api/onemind/chat/{kbflow,chatbi}/stream 返回 404 NOT_FOUND「未找到。」，admin 用同一接口正常。根因是 src/octop/api/routers/onemind_chat.py 的 _resolve_creds()调用了 ConnectorService.list_user_instances() → repo.list_by_user()，SQL 只有`WHERE user_id = ?`（只看 owner）。而站点里两个 onemind 连接器实例都属于 admin、shared=1，因此任何非 owner 用户都找不到实例，抛 404 而不是用共享实例。

## Decision

在 src/octop/infra/connectors/service.py 新增模块级 list_visible_connector_instances(repo, user_id, *, active_only, with_credentials)与对应方法 ConnectorService.list_visible_instances()：底层用 repo.list_visible(user_id)（`WHERE (c.user_id = ? OR c.shared = 1) AND (c.user_id = ? OR group_visibility_sql(RESOURCE_CONNECTOR, 'c.instance_id'))`），保持 active_only / with_credentials 过滤，并显式把 owner 行排在前面（按 (user_id != me, display_name, instance_id) 排序），让「自己有实例时优先用自己那条，否则回落到共享实例」成为确定性语义。onemind_chat._resolve_creds() 改用它，kbflow stream / chatbi stream / doc-preview 三个调用点因此同时修好。原 list_user_connector_instances()/list_user_instances() 保持 owner-only 语义不变：gateway/slash/handlers/platform.py 的 /connectors list 就是「我自己的连接器」，不应因共享而膨胀。安全边界：共享实例的凭据对「能看见该实例的用户」可用——可见性仍受 shared 标志 + 每实例分组授权（connector group grant）两层约束，不是无条件放开；未共享的他人实例仍然 404（有回归测试钉住）。
## Alternatives considered

**把 list_user_connector_instances 直接改成 list_visible**：会静默改变 /connectors slash 命令与所有 owner-only 调用方的语义，把别人的共享连接器也列进「我的连接器」列表，属于越权扩散，故只新增函数而不改旧函数。**用已有的 list_instances_for_api(user_id) 取字典列表**：它返回的是给 REST 展示用的投影（含 custom-mcp 展开、usable 标记），丢失 status/credential 过滤与 ConnectorRow 对象，且 custom-mcp 展开对本用途是噪声，改用它就得在 router 里重建过滤逻辑。**在 404 时回落到 admin 的实例**：等于绕过 shared 语义与分组授权，是硬编码的特权回退，安全上不可接受。
## Consequences

代价：新增了一个与 list_user_instances 并行的公开 API，两个函数语义相邻（owner-only vs 可见），调用方需要明确选择；已在 docstring 与调用点注释里写明差异。收益：普通用户的 OneMind 问答/问数恢复可用，且「自有优先、共享兜底」的顺序是显式排序而非依赖 SQL 的 display_name 顺序。回归测试：tests/unit/api/test_onemind_chat.py 新增 test_resolve_creds_uses_shared_instance_of_another_user与 test_resolve_creds_ignores_private_instance_of_another_user（用临时 SqlitePool + run_migrations + 真实 ConnectorService.encrypt_and_store 造 shared/非 shared 实例）。验证坐标：commit 9d92c725（分支 feature/custom-integration 与 main 同为 9d92c725，已推 OneZ10/Octop）；本地定向 tests/unit/api + tests/unit/connectors + tests/unit/test_connectors.py = 960 passed / 11 skipped；make lint、make typecheck（748 files）通过；部署重启后普通用户 id=2 的 kbflow/chatbi stream 均 HTTP 200 并有正文流式返回。

