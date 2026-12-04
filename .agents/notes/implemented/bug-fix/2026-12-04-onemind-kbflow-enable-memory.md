# Agent Note: onemind-kbflow-enable-memory

Status: implemented

## Problem

知识库问答（kbflow）的多轮对话丢失上下文：第二轮追问完全不知道第一轮说过什么，即使前端正确回传了平台返回的 conversation_id。

## Decision

Octop 发往平台 /kb_qa/site/responses 的请求体一律带 enable_memory: True，位置有两处：src/octop/api/routers/onemind_chat.py 的 _kbflow_events（SSE 代理路径）与 src/octop/infra/connectors/gateway/adapters/onemind_kbflow.py 的 _kb_qa（非流式工具调用路径）。平台的记忆按轮持久化：只有当轮请求带该 flag，平台才把这一轮的 USER/ASSISTANT 消息写入会话存储；不带则仍然返回 conversation_id，但该会话始终为空，下一轮带着它来也回放不到任何历史。因此不能只在建会话（/kb_qa/site/conversation/saveInsert，该处早已有 enable_memory: True）时打开，必须每轮都带。chatbi 不走这条路径，它靠 session_id 自身维护记忆，本次未改动。前端 onemindStreamStore 与 onemind_threads 的本地线程存储本来就正确传/存 conversation_id，无需改动。
## Alternatives considered

**只在适配器加、不改代理路由**：代理路由是 OneMind 页面实际使用的 SSE 路径，只改适配器等于没修用户看到的问题。**要求平台侧默认开启记忆**：平台不在本仓库控制范围，且默认关闭是有意的配额/隐私语义，不改上游。**把历史消息塞进 input 数组自行回放**：实测可行（平台支持 messages 数组），但会绕开平台的会话存储与引用检索，且需要本地消息格式对齐，属于更大改动，留作平台 flag 失效时的备选。**在 Octop 侧做对话历史拼接**：与上一项同因，且会与平台自身的 kb_retrieval 引用重复。
## Consequences

每轮请求多一个布尔字段，平台侧会话存储从空变为按轮累积，多轮追问恢复正常（三轮实测 T2/T3 均能引用 T1 的项目编号与负责人姓氏）。代价是这些对话现在会真实落在平台侧，包括敏感提问内容，部署方需要知道平台会话存储不再是空壳；本地 onemind_threads 的 thread 依旧独立保存，两者不互相同步。测试上两处请求体断言改为精确匹配，新增字段会同时被 tests/unit/api/test_onemind_chat.py 与 tests/unit/connectors/test_onemind_kbflow.py 锁定。

