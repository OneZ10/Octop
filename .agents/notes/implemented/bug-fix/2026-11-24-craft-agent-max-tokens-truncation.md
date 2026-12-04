# Agent Note: craft-agent-max-tokens-truncation

Status: implemented

## Problem

智能编写(write)/审核(check) craft agent 跑长任务（如生成 PPT 的 build.js）每次报错无法完成：write_file 工具参数被截断为空、build.js MISSING、execute 失败死循环。表象像工具/沙箱故障，实为模型输出 token 上限问题。

## Decision

给 craft agent config 设 max_tokens=32768：PATCH /api/agents/{id} 顶层字段 {"max_tokens":N}（继承 AgentRuntimeFields，src/octop/api/common/agent_runtime.py:65；放 config 内会被 config 模型丢弃）+ POST /api/agents/{id}/reload 热重载。根因：Qwen provider 的 models_json 无 max_output_tokens，agent 无 max_tokens 时 API 请求不带 max_tokens，Qwen 服务端默认输出上限仅~768 tokens；thinking adapter 的 reasoning 先吃掉~700，留给内容与工具参数的极少，长 write_file args 被截断成空字符串。生效路径：src/octop/infra/agents/settings/runtime_limits.py:233 _agent_max_output_tokens(cfg)=_positive_int(cfg.get('max_tokens')) → :238 agent_model_settings 仅当 config 有 max_tokens 才设 settings['max_tokens'] → :283 apply_agent_runtime_to_stream_request 并入 configurable[CONFIGURABLE_MODEL_SETTINGS] → model.bind(max_tokens=…)。负保证：provider models_json.max_output_tokens 仅 UI 元数据(providers/resolved.py:56)，不作为 API max_tokens 下发；max_tokens 必须≤模型 context_window 且服务端接受。验证：真实 PPT 任务首 model call output_tokens=9339、最终 10684（远超旧 768），build.js 19KB 完整、execute exit 0、pptx 300KB 产出并 send_file_to_user、DONE 无 error。
## Alternatives considered

**改 provider 默认 max_output_tokens**：无效——providers/resolved.py:56 该字段仅 UI 元数据，不下发 API。**改代码给 craft agent 默认 max_tokens**：部署跑旧码 92dd8cd8，改码需重启；config 热重载即时生效，故选 config；代码层默认值可作后续增强。**调 idle watchdog/流超时**：非根因，C:/Users/zhengwenkai/.octop/env 已设 LANGCHAIN_OPENAI_STREAM_CHUNK_TIMEOUT_S=0。
## Consequences

write/check 现 max_tokens=32768（已 reload 生效，未重启部署服务）。代价：其他/新建 craft agent 仍无默认 max_tokens，同根因可能复发——后续可在代码层为 conversation_mode=craft 设默认 max_tokens。32768 已验证被 Qwen 服务端接受（不报 400）。诊断要点：trajectory_events 里 write_file args_len=0 + output_tokens 卡在~768 + reasoning_tokens~700 即此症。

