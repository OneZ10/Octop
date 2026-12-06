# Agent Note: user-delete-pushed-cascade

Status: implemented

## Problem

DELETE /api/users/{id} 对持有推送副本的用户非原子：预检（_assert_agents_not_shared、assert_agents_deletable）都不查 pushed_by_user_id，逐 agent 删除循环先删掉普通 agent、轮到推送副本时 AgentManager.delete（agents/manager.py:1395）才抛 AGENT_PUSHED_IMMUTABLE，留下半删除状态；而 CLI 离线路径（_purge_owned_stores/_remove_owned_dirs）本来就静默级联删副本，两条路径行为不一致。且无管理端删除推送副本的通道（unpublish 保留 forks、archive 仅 owner），预检拒绝方案会造成死锁。

## Decision

UserManager.remove 的 agent_manager 循环里，对 pushed_by_user_id 非 None 的 agent 先调 agent_repo.mark_pushed_by(agent_id, None)（repos/agents.py:255，已有方法）清标志再 delete，与 CLI 级联行为一致。删除用户是 admin-only 路由，级联安全；AGENT_PUSHED_IMMUTABLE 保护的是 owner 日常误删推送副本，不适用于账户注销。测试 tests/unit/test_user_manager.py::test_remove_cascades_pushed_copies_with_agent_manager 用模拟 AgentManager（delete 时校验标志已清，否则抛同码错误）锁住时序。
## Alternatives considered

**预检拒绝**：把 pushed 检查加进 assert_agents_deletable 或 _assert_agents_not_shared，任何变更前整体拒绝——被否决，因为持有推送副本的用户将永远无法删除（unpublish 注释明言不删已安装副本、archive 只限 owner 自己），形成死锁，除非另加管理端删除副本通道，改动面大。
## Consequences

代价：管理员删账户会连带删除推送副本；换来：HTTP 与 CLI 两条删除路径行为一致、账户删除原子性恢复。相关：.agents/notes/implemented/feature/2026-12-04-user-workspace-isolation.md

## Follow-up: expert_push FK 层（33507ee9）

端到端复测暴露第二层：用户行仍删不掉，sqlite3.IntegrityError: FOREIGN KEY constraint failed（manager.py remove → repos/users.py delete）。根因是 migrations/027_expert_push.sql 的 expert_push.target_user_id INTEGER NOT NULL REFERENCES users(id) 没有 ON DELETE CASCADE，收到的推送记录行锁住用户行；027 已 ship（生产 _schema_version=27），不能折叠进该迁移，也不再新建迁移——改为应用层级联：repos/expert_push.py 新增 delete_for_target(target_user_id)，UserManager.remove 在 _remove_user_files 之后、user_repo.delete 之前调用，收到的推送记录先于用户行清除（与 agent 层「副本属账户」同一原则）。级联测试扩展断言目标用户的 push 行被清、他人行保留。本机 SQLite 实例 e2e 复测：DELETE /api/users/2 → 204，bob 登录 401，users 表仅剩 admin，expert_push 无 bob 行。钩子 testmon 因 repos/manager.py 改动选中 1268 个集成测试（1h48m），唯一失败为 test_memory_storage_api.py::test_backup_deletion_excludes_maintenance_and_restore 的 5 秒线程时序 flake（负载下超时），单独复跑 14.36s 通过——负载型 flake 且与本改动无关，按先例（dd8886b0）SKIP_PRECOMMIT 提交。

教训：改 repos/services 层文件会让 testmon 选中几乎所有集成测试，钩子可能跑 1h+；e2e 复测必须确认端口归属——旧 server 进程残留占端口会让人误测旧代码，uvicorn [winerror 10048] 是信号。

