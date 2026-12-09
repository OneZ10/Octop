# Agent Note: history-rail-menu-highlight

Status: implemented

## Problem

普通用户从非 /chat 页面（如 /onemind/analysis、/bridge）点左侧「历史对话」，URL 变成 /chat/C4SWHY 且高亮跳到「智能审核」；管理员在同类路径下偶尔也会看到菜单错位。根因不在菜单解析，而在 /chat 上的自动 URL 改写丢弃了 location.state。

推送副本绑定菜单（c4d067dc）之后，scopedAgentNavKeys 把 /chat/<copy id> 映射到 onemind-write / onemind-review，于是这个「无标记改写」第一次显形为菜单错位。

## Decision

历史对话的入口标记必须在聊天页内部的所有 replace 改写里活下去。
dashboard/src/pages/Chat/hooks/useChatNavigation.ts 新增模块级 helper railReplaceOptions(keepHistory)：true 返回 { replace: true, state: HISTORY_RAIL_STATE }，false 返回 { replace: true }。接口新增可选 historyRail?: boolean（默认 false）。四处改写全部改走这个 helper：agent 切换 effect、initial-nav effect（用 `const fromHistoryMenu = !routeAgentId || historyRail;` —— 裸 /chat 一定来自历史对话菜单）、stale-thread effect 的两处。
裸 /chat 分支的关键语义：/chat 上没有 agent 时，initial-nav effect 只是「恢复上次用过的专家」，它不能顺手把该专家自己的 scoped 菜单点亮。因此即便是 /chat/<agent> 这种无 thread 的简单改写也带标记。
dashboard/src/pages/Chat/index.tsx 把已有的 historyRail 传进 useChatNavigation；hub 里消费 prefillInput 之后的 `navigate(pathname, { replace: true, state: {} })` 改为 `state: historyRail ? HISTORY_RAIL_STATE : {}`；fork 新线程的导航同样按 historyRail 带标记。
dashboard/src/pages/Chat/hooks/useChatSessionActions.ts 的 handleNewChat 与 handleDeleteSession 过去 drop 了 location.state，现在统一用已有的 navState（historyRail ? HISTORY_RAIL_STATE : null），null 与改动前的「无 state」等价，非 rail 场景行为不变。
resolveSelectedKey 与 preserveChatOnHistoryNav 一行未改：它们的 historyRail 分支本来就把 historyRail=true 的 /chat/<any id> 归到 chat，问题只是标记没送到。
测试：useChatNavigation.test.tsx 新增 describe「history rail」两例 —— 裸 /chat（routeAgentId undefined，resolvedAgentId CNEDHE）改写必须带 state: HISTORY_RAIL_STATE；从专家菜单进入（routeAgentId CNEDHE 有 sessions）改写必须仍是不带 state 的 { replace: true }。原有 4 个 stale-thread 用例断言精确对象 { replace: true }，靠 railReplaceOptions(false) 保持绿。
不做的部分：没有改 Sidebar.handleNavigate / MainLayout.handleHistoryRailToggle 去给 /chat 附加 state —— 标记在聊天页内部产生即可，避免在导航入口散落同一份逻辑。也没有给 write/check 的 qa-chat / bi-chat 分支加特例：它们 resolve 到 chat 菜单本来就不受这条链路影响。
## Alternatives considered

**在 resolveSelectedKey 里加「/chat/<id> 若无 thread 就归 chat」**：否决。用户从「智能编写」菜单进入 /chat/<copy>（无 thread）时会高亮错位到历史对话，正是 c4d067dc 明确要避免的反向 bug。菜单归属取决于入口，只能靠 location.state，不能靠 URL 形状猜。

**给 Sidebar/MainLayout 的 navigate('/chat') 统一加 state**：否决（本次）。它只覆盖「从菜单进 /chat」这一条入口，聊天页内部后续的 agent 切换、stale thread 重建、新对话、删除会话、prefill 清理仍会把标记洗掉；而且导航入口会散落同一份标记逻辑。把标记收敛进 railReplaceOptions 一个地方更可控。

**把 historyRail 存进 chatStore / context 而不是 location.state**：否决。location.state 已是既有机制（preserveChatOnHistoryNav、useChatSessionActions 都在用），引入第二处真相会让刷新与前进后退的语义分叉。
## Consequences

菜单归属变成「入口决定」，因此必须保证 location.state 在 /chat 的所有内部 replace 里存活：新增任何 navigate(..., { replace: true }) 都要判断是否该走 railReplaceOptions，否则会重现这次错位。这是这条链路唯一的维护义务。

副作用是 URL 上的 state 会一直在同一个聊天页内传递（不改路径、不改历史长度，replace 语义）。刷新页面后 state 由浏览器恢复，标记仍在；直接粘贴 /chat/<copy id> 打开则没有标记，会正常高亮该副本的 scoped 菜单 —— 这是期望行为。

验证坐标：dashboard npx tsc -b → EXIT=0；npx vitest run 六个相关文件 → 47 tests passed（含新增 2 例）；eslint 四个文件 → EXIT=0。dashboard 全量 vitest 的 59 failed 是本机 jsdom localStorage 未初始化导致的环境性失败（部署仓 E:/桌面/监理源文件/Octop/dashboard 跑同一文件 useChatComposerResources.test.tsx 同样 21/21 全红），与本改动无关。

相关：推送副本绑定菜单见 .agents/notes/implemented/feature/2026-12-09-pushed-expert-menu-binding.md（本 note 修的是它引入的显形条件）。

