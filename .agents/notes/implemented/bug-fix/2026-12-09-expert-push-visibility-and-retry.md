# Agent Note: expert-push-visibility-and-retry

Status: implemented

## Problem

管理员在「专家市场 → 用户分享」卡片上点「推送」后，页面看不到任何结果：已推送副本列表不刷新，也没有失败原因；有的用户重推时后端直接返回全 0 的 counts 和空 outcomes，前端只弹一句「没有需要变更的副本」。
生产 8088 实测确认后端推送本身是可用的（created/updated/failed 都正确落库，失败行也写 expert_push），问题全在「解析阶段静默丢弃目标」和「前端只渲染四个计数」这两处：resolve_push_targets 把已持有、已停用、以及 audience=all 时必然撞名的发起者自己全部过滤成空列表，且不告诉调用方过滤了多少、为什么；前端只在 changed>0 时才刷新列表和提示成功。

## Decision

推送目标解析改为返回解释对象。`src/octop/infra/agents/experts/push.py` 新增 `@dataclass(frozen=True) PushResolution`（`targets` / `self_excluded` / `already_pushed` / `disabled`）与 `resolve_push_audience(...)`；原 `resolve_push_targets(...)` 保留为 thin wrapper（返回 `.targets`），既有调用点与测试不需改签名。

`audience="all"` 现在通过 `exclude_user_ids` 排除发起者本人（`push_published_expert` 传 `actor.id`）：模板归属人被推给自己时副本必然与自己的 agent 同名，过去这条必然失败并污染计数。**排除只对 `audience="all"` 生效**——显式 `user_ids`、`role`、`group` 里点名的人即使等于发起者仍会推送，因为那是管理员的明确意图，工具不为他做决定。被排除、已持有、已停用三种情况分别计数并回传给前端，API 响应的 `excluded` 字段为 `{self, already_pushed:[{user_id,username}], disabled}`；`counts` 只统计真实尝试，不含被排除者。

失败的推送行不再永久阻塞重推。`_STALE_PUSH_STATUSES = ("failed", "source_removed")` 表示「目标用户其实没有可用的副本」：解析阶段这类行不计入 already_pushed，`_push_one` 遇到同 pair 的 stale 行先 `expert_push_repo.delete(push_id)` 再重建。新增 `ExpertPushRepo.delete(push_id)`。唯一的 UNIQUE 约束 `(published_expert_id, target_user_id)` 因此不会把一次失败固化成永久拒绝。

停用账号的统计需要绕开 SQL 过滤：`audience="all"` 与 `"role"` 分支改用 `user_repo.list(include_disabled=True)` 后自行判 `row.disabled`，否则停用用户在查询层就被剔除，`disabled` 计数永远是 0（这个 bug 是被新单测抓出来的）。

前端 `PushExpertDrawer` 承担「说清楚发生了什么」：`handlePush` 无条件 `await loadPushes()`（失败安装同样写行，列表本来就会变），toast 分三档——`failed>0` 用 warning 报 partial、`changed>0` 用 success、否则用 info 且文案由 `describeEmptyResult` 按 excluded 明细选择（全部已持有 / 只排除了你自己 / 全部停用 / 真的没变化）；结果 Alert 从四个数字改成 `description` 里的逐条 `outcomes` 列表加 `excludedLines`；历史推送列表每行补 `row.error`（「失败原因：…」）。文案 12 个新键在 `dashboard/src/locales/{zh,en}.json` 的 `experts.published.*`。

**不做的事**：没有给 `expert_push` 加新的状态枚举（stale 复用已有的 `failed`/`source_removed`），没有改迁移，没有给 `audience` 增加「排除某人」的 API 参数（自排除只发生在 `all` 分支，写死在 push 调用链内），也没有把 `excluded` 用于任何计数汇总之外的目的。
## Alternatives considered

**前端自己过滤掉发起者**：需要前端知道「模板归属人是谁」，而 `PublishedExpertCard` 只有 published expert 对象、没有 `created_by` 的当前用户比对语义，且 API 调用方不止 dashboard（还有 CLI/脚本）。放在后端才能对所有入口一致生效。

**`audience=all` 直接把发起者计入 failed 并在 UI 上解释**：会让每次全量推送都带一条必然的失败，污染 `counts.failed` 的语义（失败应当是异常而不是常态），也让「重试失败的」这类后续逻辑无法区分真失败。

**新增 `excluded` 计数到 `counts` 里**：前端已有四个计数位与既有测试文案，混进去会让 created+updated+skipped+failed ≠ 目标总数这一直觉失效；单独字段更清楚。

**让 failed 行继续参与 already_pushed 过滤，只在前端提示「上次失败」**：用户会陷入「点了没反应、也没入口重试」的死循环，必须给真实的重推路径。

**给 stale 行做 status 翻转（failed → retrying）而不是删除**：多一个状态就要多处理迁移、查询过滤与 UI 分支，而删除后重建的行为与语义完全等价，代价更低。
## Consequences

代价：`resolve_push_targets` 与 `resolve_push_audience` 两个入口并存，读代码时需要知道后者是真实实现（注释已写明 thin wrapper）；`excluded` 是新增的 API 字段，dashboard 之外的消费者会看到多出来的键（向后兼容，未改既有键）；两个新单测把「停用账号必须计入」和「failed 不阻塞重推」锁住，后续改动这两条会被立刻打回。

收益：管理员现在能从同一次操作里看到「谁装上了、谁失败、为什么失败、谁被跳过、为什么被跳过」，不必再去翻数据库；`audience=all` 不再产生必然失败；失败过的接收者可以直接重推。验证坐标：`uv run pytest tests/unit/agents/test_expert_push.py -q` → 9 passed；`cd dashboard && npx vitest run src/pages/Experts/components/PushExpertDrawer.test.tsx` → 4 passed；`make all` → 6362 passed, 255 skipped。

相关：`.agents/notes/implemented/bug-fix/2026-12-06-user-delete-pushed-cascade.md`（删除用户时清理 expert_push 行的另一半生命周期）。

