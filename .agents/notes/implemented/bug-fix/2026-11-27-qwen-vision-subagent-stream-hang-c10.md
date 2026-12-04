# Agent Note: qwen-vision-subagent-stream-hang-c10

Status: implemented

## Problem

Octop 部署环境（本机 + SDP/IPS 内网）里 PPT 视觉 QA 子代理的网络流一旦被 IPS/隧道断流停滞，父 turn 永不结束：PPT 已交付但 UI 永转圈、cancel 打不发 done，会话假死且无错误提示。

## Decision

生产环境 C:/Users/zhengwenkai/.octop/env 第 6 行固定 LANGCHAIN_OPENAI_STREAM_CHUNK_TIMEOUT_S=300。机制：langchain_openai chat_models/_client_utils.py:617 _astream_with_chunk_timeout 对每个流块（含首块 TTFT）施加该上限；停滞 300s 即抛 StreamChunkTimeoutError→openai 客户端 6 次退避重试→task 工具失败以 ToolMessage 干净回传父 agent→turn 必然收尾。校准依据：冷启动 495K token + thinking TTFT 实测最坏 108.8s（.ttft-probe.py，httpx stream 只回 OK 不触发 IPS），300 留 ~190s 余量；最坏失败路径 6×300s≈30min 有界。定性证据：本地 mock OpenAI provider（127.0.0.1:8099 注入 stall）在 C10=5 时失败子代理 68s 干净收尾、C10=0 时无限 hang（py-spy dump MainThread 仅 IocpProactor._poll，无超时协程栈）；真实端点 E2E（write agent 派 general-purpose 子代理描述 slide-01.jpg）66.5s 正常收尾且描述准确。负保证：0=永久挂起，禁用；<110 会误杀当前规模的冷 TTFT；该值属部署副本 env，worktree/上游不带，换机部署必须显式携带。
## Alternatives considered

**改 octop-harness/deepagents 的 task 工具加子代理 deadline**：治本（atask 对 ainvoke 无超时），但要改上游库并长期维护 fork，env 一行配置零侵入即时生效，放弃；**C10 小值（5/30）**：mock 实验验证可行但会误杀 109s 冷 TTFT 的合法慢首包，放弃；**运维 IPS 白名单/HTTPS TLS 代理**（模型输出含 execute/ls 工具调用被 IPS 规则 23984 误判封 IP 的根因规避）：依赖运维流程未获批，放弃；**vision 请求改非流式**：与 harness llm/factory.py:317 streaming=True 架构相悖，放弃。
## Consequences

换来：任何断流场景下 turn 保证收尾，失败可见可重试；换掉：stall 场景最长 ~30min 才报错（重试耗尽），且 300 按当前 ~500K 上下文校准——上下文涨到 >1.5M 或换更慢模型需重新实测 TTFT 校准此值。

