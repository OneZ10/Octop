# Agent Note: scoped-chat-menu-history-rail-state

Status: implemented

## Problem

历史对话 rail 点击「智能编写/智能审核」专家头，左侧一级菜单先跳到智能编写再切回历史对话，随后侧栏只剩 write/check 自己的会话，不再展示全部专家。第一轮修复（.agents/notes/implemented/bug-fix/2026-11-27-scoped-chat-menu-history-selection.md）只改了 resolveSelectedKey 的线程层映射，假设裸面跳转不会发生、侧栏专家范围只由 pathname 决定。实际有两层独立根因：①rail 的 navigateToAgent 是两段式导航，先 navigate(`/chat/${agentId}`) 到裸面再 navigate 到线程，裸面帧会点亮 scoped 菜单；②线程 URL 一到，页面就呈现 scoped 面的形态：SessionList 把 routeAgentId 对应的专家展开成 ActiveAgentCard（折叠的 agentRow 里因此看不到它），其余专家看起来像被「砍掉」。注意 ChatSidebarPanel 的 C10 单专家过滤只作用于 minimal 布局的 MinimalAgentSessionNav 分支（ChatSidebarPanel.tsx:172）；MainLayout 左 rail 走 SessionList 分支（:190，吃未过滤的 agents），该布局下并不存在「收窄到一个」。

## Decision

入口状态放在 react-router 的 location.state：从历史对话 rail 发起的导航带 `{historyRail:true}`（layouts/sidebarHistoryNav.ts 导出 HISTORY_RAIL_STATE、isHistoryRailEntry、HistoryRailLocationState）。三处按该标记改变行为：(1) routes/index.tsx resolveSelectedKey(pathname, historyRail=false)：scoped chat 键 /chat/write、/chat/check 及其线程子路径按同一入口规则——historyRail 为假（无标记）时 claim 自己的菜单键（裸面与线程面都是），historyRail 为真时让位，落兜底 "chat"；(2) ChatSidebarPanel 新增 historyRail prop，为真时跳过 C10 的 write/check 单专家过滤；(3) preserveChatOnHistoryNav(pathname, target, historyRail) 在 historyRail 且路径为线程面（pathname.split("/").length>=4）时返回 true，让历史上下文里点「历史对话」菜单保留当前会话。Chat 页用 historyRail = resolveSelectedKey(location.pathname, isHistoryRailEntry(location.state)) === "chat" 作为「当前在历史对话面」的唯一真源，传给 useChatSessionActions（必填 historyRail）和 ChatSidebarPanel；hook 内 handleNewChatWithAgent、handleSelectSession、navigateToAgent 两段跳转以及 Chat 页 onSelectSession 的 qa/bi 与 rebind 两分支，全部 navigate(..., {state: navState})，navState = historyRail ? HISTORY_RAIL_STATE : null。MainLayout 与 Sidebar 从各自的 useLocation().state 读标记。

负向保证：无标记时行为与上游一致——左侧菜单入口（/onemind/write|review → Navigate 到 /chat/write|/check）、直接输入 URL、浏览器刷新都不带 state，scoped 裸面与其线程面都点亮自己的菜单（在智能编写/智能审核菜单里点会话、来回切换会话都留在该菜单）、rail 仍是 scoped 形态（minimal 布局下收窄到单专家，MainLayout 下当前专家展开成卡）。标记不进 URL：会话 URL、分享链接、收藏夹均不含入口信息。qa-chat/bi-chat 线程不依赖该标记（其 agent id 不与菜单路径碰撞，本就落 chat 兜底），带标记只为在它们之间来回切换时保持上下文。

修订（5ed56c5c）：2a8040e8 曾把 /chat/write、/chat/check 的线程子路径无条件归到历史对话，导致从智能编写/智能审核菜单点历史会话会跳回历史对话菜单；线程面改为与裸面同一入口规则后修复，controlAdminPath.test.ts 不再把该错误行为钉成期望。
## Alternatives considered

**search 参数 ?from=history**：被拒——需要在 hook 的 4 处 navigate、Chat 页 onSelectSession 两分支、MinimalRecordsHost 等所有 chat 导航点透传参数，会话 URL 与分享链接被污染，且刷新后参数仍在会把「菜单入口后刷新」也变成历史语义，回归面更大。**history 专用路由 /chat/history/:agent/:thread**：被拒——要新增路由表项并改动所有生成线程 URL 的位置，路由层面侵入大；同一会话会有两个 URL。**只修 navigateToAgent 跳过裸面（等线程列表加载后一次跳转）**：不够——能消除闪跳帧，但到达线程后线程层映射仍会把 /chat/write/<thread> 点亮成 scoped 菜单，一级菜单照样跳走；且加载期间无 URL 反馈。**把 rail 专家范围改成只看菜单 selectedKey 而不看 routeAgentId**：被拒——ChatSidebarPanel 不知道 selectedKey，需要从 MainLayout 逐层传 prop 或新建 context；而 historyRail 标记同时驱动菜单映射与 rail 过滤，用同一个真源更不易漂移。**接受刷新漂移的替代（sessionStorage 持久化标记）**：被拒——增加状态同步与清理逻辑，而刷新回落到 scoped 行为是今天已有的现状，无功能丢失。**线程子路径无条件归历史对话（2a8040e8 的写法）**：被拒——不区分入口，从智能编写/智能审核菜单里点会话、切换会话都会被拉回历史对话菜单，是第三轮用户报告的回归（5ed56c5c 修复）。
## Consequences

代价：(a) 从历史对话打开的 write/check 线程刷新后 location.state 丢失，回落为 scoped 面（智能编写菜单亮、rail 为 scoped 形态）；用户点「历史对话」菜单可回，无功能丢失但有一次语义切换。(b) 标记依赖每一次导航显式传递 state，漏传一处就会在该路径回落 scoped 行为——已覆盖当前 chat 页全部 navigate 调用点，新增导航点时须带上 navState。(c) useChatSessionActions 多一个必填参数，调用方（仅 Chat/index.tsx）必须提供。

换来：历史对话里点智能编写/智能审核与点知识库问答/智能问数行为一致——一级菜单不动、rail 保持全部专家、直接在该专家下切换；菜单入口与刷新零回归；改动局限在 7 个源文件 +3 个测试文件，无新路由、无 URL 变化。验证：vitest 24/24（controlAdminPath 16、sidebarHistoryNav 5、ChatSidebarPanel.scope 3），tsc -b 与 eslint 通过；Playwright E2E 20/20（历史入口：智能编写/智能审核全程历史对话菜单、切同专家另一会话仍在；菜单入口：裸面与线程面保持各自菜单；直接访问线程 URL 回到本菜单）；提交 2a8040e8 + 5ed56c5c。

