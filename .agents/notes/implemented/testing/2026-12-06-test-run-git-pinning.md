# Agent Note: test-run-git-pinning

Status: implemented

## Problem

本机捆绑的 niugit(2.56.0.windows.4) 在一次全量 pytest --testmon hook e2e 中忽略 cwd：tests/unit/git 的 init/add/commit 落到仓库根产生 8 个杂项提交，tests/integration/test_git_api.py fixture 的 `git config user.name Test` 写进共用 .git/config，此后所有提交身份变 Test。仅靠 _helper 护栏（skip 止损）每次全量仍丢用例且风险长存。

## Decision

测试子进程的 git 统一钉到标准 Git for Windows：tests/unit/git/_helper.py 的 _git 读 OCTOP_GIT_BINARY（与 octop.infra.git.binary.resolve_git_binary 同一开关，保持语义一致），tests/integration/test_git_api.py 弃本地 _git 改用共享 helper（顺带获得 bare-init 感知护栏）。接线层是 Makefile 的 `-include $(REPO_ROOT)/Makefile.local`：该文件 gitignore、仅存在于本机，export OCTOP_GIT_BINARY=E:/tools/mingit/mingw64/bin/git.exe 并把 TMPDIR/TEMP/TMP 指到 E:/tmp。负向保证：交互 shell 的 PATH 不动；CI/其他克隆无此文件，-include 静默跳过零影响；tests 中断言 resolve .source 的用例全部位于 @posix_only（Windows 必跳），env 注入不破坏任何断言。边界：make/hook 触发的测试才被注入，裸 `uv run pytest` 不经 make 仍用宿主 git（护栏仍在，会 skip 而非污染）。

同一个 Makefile.local 还承担 Windows UTF-8 环境：export PYTHONUTF8=1 与 PYTHONIOENCODING=utf-8。此前「本机跑测试必须设 PYTHONUTF8=1」只是一条靠人记住的口头约定，hook 恰恰在未设置的 shell 中被触发。一次未带该变量的全量 make test 出现 23 个失败（19 个 UnicodeDecodeError gbk，集中在 db 迁移用例；4 个 vendor_wheels 的 TypeError NoneType，是同一根因的另一种表现），与 git 改动无关。经 make 注入后（shell 中显式清除两个 UTF-8 变量）同一批 23 个用例全部通过，因果由此确认。
## Alternatives considered

**全局把 PATH 切到 Git for Windows**——影响面超出问题域（问题只在全量 pytest 场景），且 niubash 与 Git for Windows 两套 MSYS 混用可能在 hook 的 make/路径翻译上引入新问题，用户也明确不想动日常 shell；**给每个测试 git 调用显式 --git-dir/--work-tree**——是绕开不是修复，散落在所有子命令调用点；**只留 _helper 护栏不换 git**——永久跳过受影响用例（还曾因护栏自身的 bare-init 假阳性多跳 1 个），且全量运行下杂项提交/身份污染风险仍在。
## Consequences

代价：本机多一个必须存在的未跟踪文件（丢了就退回护栏 skip 模式）；裸 uv run pytest 不受保护。代价补充：未经 make 的裸 pytest 仍可能因 GBK 解码失败，这是 Windows 本机运行测试的既有约束，不是本次引入的。买到：真实 hook e2e（format/lint/typecheck/testmon/前端构建）EXIT=0 全绿、tests/unit/git 44 passed/5 skipped（两种 git 下一致）、无杂项提交、恢复被假阳性跳过的 bare-init push 用例；git init 忽略 cwd 这一整类故障被从测试路径移除。

