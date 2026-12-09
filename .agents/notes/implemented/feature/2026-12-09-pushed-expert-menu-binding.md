# Agent Note: pushed-expert-menu-binding

Status: implemented

## Problem

普通用户左侧有「智能编写」「智能审核」两个常驻菜单（sidebarNav.tsx 的 onemind 段，硬编码 path /onemind/write 与 /onemind/review）。这两个菜单原本固定重定向到 /chat/write 与 /chat/check —— 即发布者（admin）自己的 write/check agent。管理员把这两个专家推送给普通用户后，副本以新 agent_id 存在于该用户账号下（如 9KZZQ1），但点菜单依旧进入发布者的专家或 404，副本没有被任何入口接住。需要让菜单指向「当前用户自己的那个副本」。

## Decision

菜单路由在渲染时按 agent 数据解析，不在路由表里静态绑定。

后端 src/octop/api/routers/agents.py 给每行 agent 增加 expert_source 字段：当行的 published_expert_id 非空时，回查 published_expert_repo.get(pid).source_agent_id 得到源 agent 的字符串 id（write / check / main / …）。helper 为 _published_sources(server, rows) 与 _row_expert_source(server, row)，list_agents 两个分支各批量算一次，get_agent / patch_agent 走单条版本。agents 表不加列——源信息本来就只在 published_experts 表里，避免冗余与回填。

前端 dashboard/src/layouts/scopedExpertNav.ts 是唯一映射处：SOURCE_NAV_KEYS = { write: "onemind-write", check: "onemind-review" }；scopedExpertNavKey(agent) 读 expert_source 返回 nav key 或 null；scopedExpertAgentId(agents, navKey) 从该 key 的副本里优先挑 pushed_by_user_id 非空的那个（找不到再退到第一个副本，最后 null）；scopedExpertNavIndex(agents) 产出 agent_id → navKey；chatRouteAgentId(pathname) 解析 /chat/<id>[:/thread]。

两个菜单页面因此变成纯跳转器：dashboard/src/pages/OneMind/ScopedExpertRedirect.tsx 读 useAgent()，loading 时渲染 BrandLoading（必须先等首次 agent 拉取完成，否则会读到空列表而落到发布者的 write/check 上），然后 Navigate 到 /chat/<自己的副本>，没有副本时 fallbackAgentId 保持原行为。Write/index.tsx 传 navKey="onemind-write" fallbackAgentId="write"，Review 传 onemind-review / check。

同时把「当前在副本会话里」这件事接入三处既有判定，否则会出现菜单高亮错位与历史返回异常：resolveSelectedKey(pathname, historyRail, scopedAgentNavKeys?) 在精确匹配之后、前缀匹配之前，若 chatRouteAgentId 命中索引返回对应 nav key（historyRail=true 时不生效，保持 chat 语义）；preserveChatOnHistoryNav 第 4 参同理，使副本会话点「历史对话」仍回到 /chat 列表；ChatSidebarPanel 通过 scopedAgentNavKeys prop 把副本 agent_id 视同 write/check 的 scoped rail（只显示该副本，不显示全部 agent）。

边界：nav key 保持静态（onemind-write / onemind-review 仍在 SIDEBAR_NAV_KEYS 白名单内），只改跳转目标。因此 Sidebar 的布局持久化（sidebarNavLayout.sectionsFromLayout 用 catalogKeys 过滤）不会因副本增删而变化。不做的部分：Q&A（onemind-qa）与问数（onemind-analysis）没有接这条链路——它们的会话是多 agent 可切换的，不像 write/check 是单一专家；未推送副本的用户（以及 admin 自己）完全走 fallbackAgentId，行为与改动前一致。
## Alternatives considered

**一副本一菜单项（动态 nav key）**：为每个被推送的副本生成独立菜单项。否决原因：sidebarNavLayout 用 catalogKeys 过滤已保存布局，动态 key 会在布局重建时被丢弃或串位，且用户会看到 5+ 个「智能编写」条目。少改两行代码，换来布局系统与菜单语义双崩。

**在路由表里写死 /onemind/write → /chat/<某 id>**：否决，副本 id 每用户不同，路由表是静态的。

**前端多打一次 GET /api/experts/published 再自己 join**：否决。该接口返回全部已发布模板（含 source_agent_id），但要按 published_expert_id 关联到 agent 行仍是一次前端 join；expert_source 直接挂在 agent 行上让 Sidebar/Chat/路由三处零额外请求，且是同一个鉴权上下文。

**agents 表加 source_agent_id 列**：否决。源信息已存在 published_experts，加列要写迁移（SQLite + PG 成对）、回填、并保持与发布表同步，收益为零。
## Consequences

菜单从「固定入口」变成「按用户数据解析的入口」，副作用是菜单点击依赖 agents 已加载：ScopedExpertRedirect 因此在 loading 时显示 BrandLoading 而不是立即跳转，首屏多一次极短等待（agents 请求本来就在 App 启动时发出）。若后端漏掉 expert_source 字段，前端会静默退回 fallback（/chat/write），症状是「普通用户又进了发布者的专家」——这是这条链路的单点，测试覆盖在 tests/integration/test_published_experts.py::test_pushed_copy_reports_its_source_expert（断言副本的 expert_source 等于源 agent id、源 agent 自身为 None）与 dashboard 的 scopedExpertNav.test.ts。

映射表 SOURCE_NAV_KEYS 目前只有 write / check 两项，新增带常驻菜单的专家需要同时改这张表和 sidebarNav 的 nav key 白名单——这是有意的显式成本，避免任意被推送的专家都去抢菜单。相关：上一轮推送可见性修复见 .agents/notes/implemented/bug-fix/2026-12-09-expert-push-visibility-and-retry.md（本 note 依赖其落库的 published_expert_id / pushed_by_user_id 字段）。

