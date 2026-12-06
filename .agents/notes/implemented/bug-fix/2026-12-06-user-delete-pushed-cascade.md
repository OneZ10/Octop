# Agent Note: user-delete-pushed-cascade

Status: implemented

## Problem

DELETE /api/users/{id} 对持有推送副本的用户非原子：预检（_assert_agents_not_shared、assert_agents_deletable）都不查 pushed_by_user_id，逐 agent 删除循环先删掉普通 agent、轮到推送副本时 AgentManager.delete（agents/manager.py:1395）才抛 AGENT_PUSHED_IMMUTABLE，留下半删除状态；而 CLI 离线路径（_purge_owned_stores/_remove_owned_dirs）本来就静默级联删副本，两条路径行为不一致。且无管理端删除推送副本的通道（unpublish 保留 forks、archive 仅 owner），预检拒绝方案会造成死锁。

## Decision

UserManager.remove 的 agent_manager 循环里，对 pushed_by_user_id 非 None 的 agent 先调 agent_repo.mark_pushed_by(agent_id, None)（repos/agents.py:255，已有方法）清标志再 delete，与 CLI 级联行为一致。删除用户是 admin-only 路由，级联安全；AGENT_PUSHED_IMMUTABLE 保护的是 owner 日常误删推送副本，不适用于账户注销。测试 tests/unit/test_user_manager.py::test_remove_cascades_pushed_copies_with_agent_manager 用模拟 AgentManager（delete 时校验标志已清，否则抛同码错误）锁住时序。
## Alternatives considered

**预检拒绝**：把 pushed 检查加进 assert_agents_deletable 或 _assert_agents_not_shared，任何变更前整体拒绝——被否决，因为持有推送副本的用户将永远无法删除（unpublish 注释明言不删已安装副本、archive 只限 owner 自己），形成死锁，除非另加管理端删除副本通道，改动面大。
## Consequences

代价：管理员删账户会连带删除推送副本（推送记录行仍留在 expert_pushes 表，与 CLI 路径净效果一致，属既有语义）；换来：HTTP 与 CLI 两条删除路径行为一致、账户删除原子性恢复。相关：.agents/notes/implemented/feature/2026-12-04-user-workspace-isolation.md

