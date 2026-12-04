# Agent Note: onemind-kbflow-missing-citations

Status: implemented

## Problem

知识库问答偶尔完成作答但原文引用整块不显示。需要判定是上游 kbflow 没有返回检索结果，还是我方代理或前端把它丢了。

## Decision

判定结论：上游 kbflow 在该轮没有做检索，引用数据从未产生；我方代理与前端渲染无丢失。
链路事实：src/octop/api/routers/onemind_chat.py 的 _kbflow_events 只在 response.completed 的 metadata.kb_retrieval.chunks 非空时下发 type=citations；前端 dashboard/src/pages/OneMind/Qa/onemindStreamStore.ts 落到 turn.extras.citations，由 ChatPanel.tsx 交给 CitationsBlock 渲染。实测有 chunks 的轮次全链路正常（81 条，doc_name/score/segment_id 齐全）。
平台侧行为：POST {base}/kb_qa/site/responses 的请求体只有 model/input/instructions/stream/temperature/top_p/max_tokens/penalties/app_id/conversation_id/invoke_from/enable_memory/messages，没有任何检索开关；一轮是否带 citations 取决于该轮模型是否自发调用检索工具。走 function_call 才有 chunks；直接作答时 kb_retrieval.chunks=[]，pageindex_hits 恒为 0。同一问题重跑会波动：给我最新的公司介绍 5 次里 4 次 81 条以上、1 次 0 条；A06属于什么违章 5 次里 1 到 2 次有、其余 0 条。
不能靠调参消除：enable_memory=false 只让回答更长、不改变是否检索；/kb_qa/site/v2/responses 传 app_id 直接 422 request_invalid；/kb_tool/search 与 /kb_base/retrieval 用 connector 的 api_key 或 internal_token 都是 401（无效或过期的访问令牌）；/kb_qa/site/detail 是平台自身 500（State object has no attribute site），无法读取或改写 app 级检索配置。
代理侧加 instructions 强制先检索也试过：HARD 版对 A06 类业务问题把命中率从约 20% 提到 5/5，但对请问2025年共有多少个项目仍是 1/5，对闲聊类问题会误触发一次检索；SOFT 版反而更差。故一期落定：不改代理行为、不加 instructions，把未命中如实呈现；根治方向在平台侧调整 app 的检索策略（retrieval_mode / score_threshold / relcheck 等）。
## Alternatives considered

代理侧兜底补检索（citations 为空时再调 /kb_tool/search）：被否。该端点用现有 api_key 与 internal_token 都 401，需要平台额外授权 Tool 白名单；且它只能给相关片段，无法还原模型实际依据了哪些原文，会给出误导性引用。
在请求里加 instructions 强制先检索：被否。实测只对部分问法有效（A06 类 5/5，项目数量类 1/5），还会对闲聊误触发检索、拉长延迟，把一种不确定性换成另一种。
关闭 enable_memory 或改走 v2 端点：被否。enable_memory 不改变是否检索；v2 端点传 app_id 直接 422。
前端凭空补一段未命中知识库的引用块：暂缓。需要先确认产品口径（用户可能不希望看到空状态提示），本轮只要求定位问题。
## Consequences

代价：偶发无引用的现象会一直存在，直到平台侧调整 app 检索策略；我方不做伪造或兜底引用，避免给出无法追溯的出处。收益：结论有实测支撑（同一问题多次重跑、多端点对比、两类凭据 401 对照），排除了我方代理与前端渲染的嫌疑；后续要改只需在平台侧动手或新增明确的 UI 提示，不必重复排查这条链路。验证：直连上游 5 次重跑矩阵、/kb_tool/search 与 /kb_base/retrieval 鉴权探针、部署版前端实测（有 chunks 时原文引用与展开引用正常展示）。

