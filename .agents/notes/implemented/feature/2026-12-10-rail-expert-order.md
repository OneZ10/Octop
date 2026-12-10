# Agent Note: rail-expert-order

Status: implemented

## Problem

历史对话侧栏的专家顺序完全由 pin + recent/newest/oldest 决定（dashboard/src/pages/Chat/utils/pinnedExpertsPrefs.ts sortExpertsByPin），所以 知识库问答、智能问数、智能编写、智能审核 四个常驻专家的位置随最近使用时间漂移，普通用户拿到的是推送副本（/chat/<copy id>），在侧栏里更是散落各处。管理员和普通用户都要求这四项固定排在最前，其余专家继续往后排。

## Decision

新增 dashboard/src/pages/Chat/utils/railExpertOrder.ts，把顺序固化为常量 RAIL_EXPERT_ORDER = ["qa-chat", "bi-chat", "write", "check"]（知识库问答 → 智能问数 → 智能编写 → 智能审核），并提供 railExpertRank(agent) 与 sortByRailExpertOrder(agents)。railExpertRank 先按 agent_id 命中，命中不到再看 agent.expert_source（/api/agents 返回的源专家 id），因此普通用户的推送副本（如 CNEDHE/expert_source=write、C4SWHY/check）排在各自源专家的位置上，无需按副本 id 维护映射表。

sortExpertsByPin 增加可选第四参 railRank：给出时先按 rail 名次排序（rail 专家永远在最前，非 rail 返回 null 排在其后），rail 名次相同才落入原有 pin → recent/newest/oldest 逻辑。三个入口全部接入：SessionList.tsx、MinimalAgentSessionNav.tsx 的 sortExpertsByPin 调用传 railExpertRank；MinimalAgentSessionNav 的 preserveOrder 分支（调用方已排好序）改走 sortByRailExpertOrder；ChatSidebarPanel.tsx 里原来内联的 prio 数组排序删除，统一用 sortByRailExpertOrder(agents)。

不做的部分：不改后端，不改 /api/agents 字段，不动 pin 的存储格式与 useExpertSort 的三种模式；非 rail 专家的相对顺序完全保持原样（stable sort）。pin 的语义被收窄为「在 rail 四强之后给其他专家置顶」，rail 专家的相对顺序不可被 pin 或排序模式改变。
## Alternatives considered

**继续用内联 prio 数组（ChatSidebarPanel 原实现）**：它只看 agent_id，普通用户的副本 id 不在数组里，全部落到 99，于是副本顺序取决于后端返回顺序；扩成按 expert_source 判定又需要在三处重复实现，且 SessionList/MinimalAgentSessionNav 的 pin/recent 排序会覆盖它。

**在 Sidebar/AgentContext 里全局重排 agents**：会影响 @提及、专家选择器、欢迎快捷卡等所有消费方，改动面远大于需求，且这些地方本来就不该有固定顺序。

**让 pin 优先于 rail 顺序**：用户明确说「先按照知识库问答、智能问数、智能编写、智能审核这个顺序」，把 pin 放前面会让用户置顶任一专家就打乱该顺序，与需求冲突。

**按副本 id 维护映射（后端下发 rail 名次字段）**：每推送一次就多一个新 id，映射表需要跟着后端状态走，而 expert_source 已经能唯一确定归属。
## Consequences

rail 四项在所有历史对话侧栏（经典 SessionList、minimal rail、非 chat 路由的 MinimalRecordsPane）都固定在最前，管理员与普通用户的副本表现一致；代价是 pin 不再能把这四项以外的专家提到它们前面，用户若想置顶其他专家只能排在四强之后。新增专家默认落到 rail 之后的 pin/recent 组，未来若要调整四强顺序只改 RAIL_EXPERT_ORDER 一处。测试：dashboard/src/pages/Chat/utils/railExpertOrder.test.ts 覆盖名次映射（含副本按 expert_source 归位）、非 rail 返回 null、稳定排序、以及作为 railRank 传入 sortExpertsByPin 时压过 pin。相关：.agents/notes/implemented/feature/2026-12-09-pushed-expert-menu-binding.md（副本绑定左侧菜单）与本条共用 expert_source。

