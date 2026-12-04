# Agent Note: user-workspace-isolation

Status: implemented

## Problem

多用户共用一台主机时，所有 agent 的本地后端 root_dir 都是宿主机根（Windows 为 C:/，POSIX 为 /），任何用户创建的 agent 都能读到整机文件；共享专家又让多个用户共用一个 agent 实例，工作区与记忆完全混在一起，既不安全也无法按用户计费/审计。

## Decision

本地后端默认根从「宿主机根」改为「per-user 目录」，并且只在 create 链路注入、更新链路不改写既有工作区。

**默认根**由 `resolve_user_workspace_root`（src/octop/infra/users/resource_policy.py）解析，优先级为：用户策略 `workspace_root_dir` > 环境 `OCTOP_PER_USER_ROOT` > `{OCTOP_HOME}/users/<username>`（PathLayout.user_dir）；容器部署（`running_in_container()`）返回 None，保持 harness 自己的默认，不做宿主目录隔离。`apply_workspace_root_to_config(fill_missing=True)` 在 create 时把缺省/主机根哨兵的 backend 吸附到该目录，越界的显式 root_dir 抛 `WORKSPACE_ROOT_RESTRICTED`（403 语义）。`manager.update` 只在「已存工作区本来就在 jail 内」时才 clamp（`persisted_workspace_within_root`），避免把老 agent 的文件 root 改走。

**工作区形态**沿用既有的 scoped 约定而不是新的绝对路径：当 root_dir 不再是 host sentinel 时 `uses_scoped_workspace_default` 为真，`seed_workspace_dir_on_create` 把 config["workspace_dir"] 写成 agent-facing 的 `/.octop/workspaces/<agent_id>`，磁盘上落在 `{user_root}/.octop/workspaces/<agent_id>`。这个值对 harness 直接可用，Windows 上由 `harness_workspace_path` 映射回宿主路径。

**技能包**在隔离根下会全部被判为不支持，因为 `_backend_supports_host_skill_packages` 原来只认「root_dir 是主机根」或「root_dir == workspace_dir」。实测（探针 + octop_harness/backends/workspace.py 的 `_backend_storage_key`）证明技能包能挂载的唯一条件是包目录落在 workspace_dir 之内，与 root_dir 是否主机根无关；旧代码在 Windows 上其实是「校验放行、运行时 PermissionError」，被 `list_skill_summaries` 的异常兜底掩盖成技能不出现。因此判定放宽为「root_dir 是 workspace_dir 的祖先（含相等）」，前端镜像 `agentBackendForm.ts` 的 `isSamePathOrWithin` 同步。**没有**改成把包内技能复制进工作区（会破坏 package-only 写守卫的 FORBIDDEN 语义），也没有引入 composite 只读路由（需要改 harness），也不必再用 junction/符号链接（`Path.resolve()` 会解引用，实测仍被 jail 拒）。

**迁移可回滚**：`apply_workspace_migration` 在动手前写 `apply` manifest，`rollback_workspace_migration`（同文件）逆放这份 manifest——把每个 workspace 从 `to_workspace` 搬回 `from_workspace`、反向重写文本引用、恢复 `workspace_dir` 与 `backend.root_dir`，再写 `rolled-back` manifest。CLI 用 `octop admin migrate-workspaces --rollback <manifest>`，与 `--apply` 互斥。manifest 只记录 apply 真正改过的那两个字段（外加 `had_backend`，因为 apply 会给没有 backend 的 agent 造一个 local_shell 块，回滚必须能整块删掉），不落任何凭据 blob。回滚前若某个 `from_workspace` 已存在则直接拒绝（`source already exists, refusing to merge`），不做目录合并。计划阶段另加两道防线：`username` 必须是单段目录名（含 `/`、`\`、`:` 或为 `.`/`..` 的 agent 直接跳过），且 `to_workspace` 必须 `resolve()` 后落在 per-user 根内，否则记 `target_outside_user_root` 冲突。

**未做的事**：Windows/macOS 上这不是 OS 级囚笼，只是把可见范围从整机缩到用户目录（设计文档 3.2 已明确写出）；容器部署完全不受影响；`delete_user` 的护栏（存在 is_shared/team 引用的 agent 时拒绝）是另一条独立护栏，不在此默认根逻辑内。
## Alternatives considered

**只报错不降级（B 方案）**：把守卫保持严格、把三个技能包集成测试改成期望 SKILL_PACKAGE_BACKEND_UNSUPPORTED。放弃原因：隔离根下所有用户会彻底失去技能包能力，属于功能回退，而旧行为在 Windows 上本来就没有真正工作过。

**复制包内技能进工作区（A 方案）**：与 copy_policy=snapshot 一致，隔离不被破坏。放弃原因：复制出的 SKILL.md 会变成 workspace manifest，`_guard_package_only_skill_write` 会在 workspace 分支提前 return，从而击穿「包内技能不可写、必须先 copy」的语义，需要连带重写写守卫和三个集成用例，改动面远大于判定放宽。

**composite 后端加只读路由指向全局 skill-packages（C 方案）**：放弃原因是这要求 harness 理解新的路由语义，等于跨仓改 octop-harness，而本次改动的边界只在本仓。

**工作区内放 junction/符号链接指向全局包目录**：已实测否证——`_backend_storage_key` 用 `Path.resolve()` 组合 workspace 路径，会解引用链接再 `relative_to`，仍然抛 PermissionError。
## Consequences

代价：技能包挂载在 Windows 生产机上依然不会真正生效（校验通过但 harness 读不到），只是不再误报 400；要真正可用需要 harness 侧支持工作区外目录。默认根改动让 11 个既有集成断言失效（bootstrap/invites/experts/acp），已按新语义改成 per-user 根与 `/.octop/workspaces/<id>`，其中 acp 用例改为使用隔离根之内的 scoped 目录以保持「scoped 且非主机根」语义。

收益：新建 agent 默认落在 `{OCTOP_HOME}/users/<username>`，显式越界 root_dir 在 create 时即被拒；老 agent 的工作区不会被 update 悄悄搬走。迁移工具 `octop admin migrate-workspaces`（src/octop/infra/users/workspace_migration.py）给出 move/skip/conflict 计划并写 manifest，dry-run 不落盘；`--apply` 可被 `--rollback` 撤销。

在副本上演练过真实库（PG `octop_dryrun` 克隆 + 生产 `OCTOP_HOME` 路径）：6 个 agent 全部 `move`、0 冲突——main/G08DHV 从 `C:/Users/zhengwenkai/.octop/agents/*`、bi-chat/qa-chat/write/check 从 `E:/octop/*`，一律迁往 `C:/Users/zhengwenkai/.octop/users/admin/<agent_id>`，root 收敛到 `.../users/admin`。真实库未执行 apply。

遗留：`make all` 在当前 Windows 机器上仍有 5 个 fail（personas×3、memory_defaults、skill_packages 跨用户推送），已用 HEAD worktree 复跑确认它们在基线 c14c35c9 上同样失败，属环境/既有问题而非本改动回归；最近一次全闸（含回滚改动）为 5 failed / 6350 passed / 255 skipped（30m41s）。跑法必须带 PYTHONUTF8=1 与 REPO_ROOT 覆盖（make 的 REPO_ROOT 由 pwd 得出，Windows 下与 CURDIR 的盘符路径不一致），且要用后台 job 分段等待，直接跑会超单次超时。

