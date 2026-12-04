# Agent Note: model-level-max-tokens-default

Status: implemented

## Problem

模型配置里的 max_output_tokens 此前仅 UI 展示（providers/resolved.py），不下发 API；运行时只读专家级 max_tokens（settings/runtime_limits.py）。专家未配时请求不带 max_tokens，服务端默认输出上限（Qwen 约 768）截断长工具参数，致 craft 任务（如生成 PPT 的 build.js）失败。用户希望模型级配置全局生效、个别专家再单独覆盖。

## Decision

模型级 max_output_tokens 现为全局默认输出上限，优先级 专家级 max_tokens > 模型级 max_output_tokens（或 legacy max_tokens）> 服务端默认。runtime_limits.agent_model_settings 与 apply_agent_runtime_to_stream_request 接受 keyword model_max_tokens 作 fallback（专家值存在则优先）；ProviderStore.get_model_max_output_tokens(ref) 读 usable 模型配置的 cap；AgentManager._prepare_stream_request 经新 _stream_model_max_output_tokens 解析生效模型 ref（request.model→configurable.model→thread override→expert default_model；空/auto 时 resolve_explicit_default_model→resolve_fallback_model_ref）并传入。负保证：opt-in——模型未配 cap 时行为与之前完全一致；专家级 max_tokens 始终覆盖模型默认；AUTO 路由用 fallback 模型的 cap（近似）。提交 6d479555，3 单测，Windows 快闸全绿（ruff、mypy --strict 697、pytest 4831 passed）。
## Alternatives considered

**改 resolved.py 让 UI 字段直接生效**：那只是展示层，运行时不读它，无效。**给 craft agent 硬编码默认 max_tokens**：不如模型级灵活，且新建专家仍漏。**只在专家级逐个配**：能修但需逐专家配置，用户明确要全局默认。
## Consequences

全局只需在模型配置填一次 max_tokens，个别专家覆盖。代价/局限：AUTO 路由在多模型异构 cap 时取 fallback 模型的 cap，是近似（实际路由模型可能不同）。需部署（重启）才在运行实例生效；当前运行实例仍是旧码 + 专家级 config 修复（write/check=32768，PPT bug 已 live 修复）。未 push；部署连带上游合并 cbf74177，待用户决策。

