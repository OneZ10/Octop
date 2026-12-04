# Agent Note: scoped-chat-menu-history-selection

Status: superseded — 见同目录 2026-11-27-scoped-chat-menu-history-rail-state.md（第一轮只改线程层映射，未覆盖 rail 两段式导航的裸面帧与 C10 rail 过滤；现改为按 location.state.historyRail 入口标记区分）。

## Problem

Octop dashboard 侧栏历史 rail 点击 write/check 专家的会话会导航到 /chat/<agent>/<thread>，该 URL 同时是「智能编写/智能审核」scoped 菜单面的 URL 空间；resolveSelectedKey 的最长前缀匹配把线程 URL 也点亮成 scoped 菜单键，用户从历史对话进入却被左侧菜单跳转到智能编写/智能审核。qa-chat/bi-chat 的 agent id 与任何菜单路径无碰撞，所以同样操作留在历史对话——行为不对称。

## Decision

routes/index.tsx resolveSelectedKey 现在对 pathToKey 中的 scoped chat 键（/chat/write、/chat/check）只在裸面生效：精确匹配命中裸面不变；前缀循环里若 pathname.slice(key.length+1) 非空（即带 threadId）则 continue 跳过 claim，落兜底 pathname.startsWith("/chat/")→"chat"。裸 /chat/write|/chat/check（智能编写/智能审核菜单入口，经 pages/OneMind/{Write,Review} 重定向）保持点亮 scoped 菜单。断言见 dashboard/src/routes/controlAdminPath.test.ts（scoped chat history menu selection 组）。
## Alternatives considered

**URL 区分入口**：历史 rail 点击带 ?from=history 参数或新增 /chat/history/... 路由，让 resolveSelectedKey 按来源区分——被拒：需要同时改导航、路由表与参数透传，侵入大，违背 simplicity-first；且 resolveSelectedKey 只吃 pathname。**改会话点击的目标 URL**：无替代路由能渲染指定 agent 线程（路由就是 /chat/:agentId/:threadId），等于要新造路由面。
## Consequences

代价：在 scoped 面内打开 write/check 线程时菜单高亮切到历史对话（与旧注释「scoped routes keep their own menu selected」意图相反，该注释已改写）。换来：菜单语义统一——专家线程 URL 一律归历史对话，与 qa-chat/bi-chat 先例一致；qa 专家面靠 /onemind/qa?thread= 独立 URL 空间保持自己的菜单，不受影响。 Sidebar data-nav-key 是选中态标记（inline background=var(--fn-sidebar-item-active-bg)），E2E 可用 [data-nav-key] 断言。

