# Agent Note: chatbi-think-prefix-split

Status: implemented

## Problem

ChatBI 的流式回复里，中间过程（意图识别、知识检索、参考文件读取）先于最终答案到达，平台只发闭合 `</think>`、从不发开标签 `<think>`。前端 store 只有在流里出现 `<think>` 开头时才把内容当思考，因此闭合标签到达之前的每一轮 delta 都把中间过程写进 `{type:"text"}` 正文块；用户打开「折叠思考过程」后，这段前缀仍然显示在对话气泡里。

## Decision

把 ChatBI 流的解析收敛到一个纯函数模块 `dashboard/src/pages/OneMind/Qa/onemindStreamParse.ts`。`splitChatbiStream(raw)` 以 `raw.indexOf("</think>")` 为界：闭合标签存在时，之前是 think、之后是 answer；不存在时整段 buffer 都是 think、answer 为空。因此流式过程中闭合标签到达前的内容永远落在 `contentBlocks` 的 thinking 块里，由 `AssistantProcessSummary` 的折叠逻辑控制显隐，绝不进入答案气泡。结束时的 `finalizeChatbiStream(raw)` 做兜底：整条回复始终没发 `</think>` 时，全部内容提升为答案（think 为空），避免把整条回答藏进折叠块；`onemindStreamStore.ts` 的 `finish()` 在 chatbi 模式下用它对 assistant 消息做最后一次 content/contentBlocks 重写。解析函数不依赖 React，单测直接覆盖流式前缀、闭合切分、剥离开标签、只到闭合标签、settle 无标签、settle 有标签六种形态，store 层另有两条用例锁定 finish 的两种分支。
## Alternatives considered

**在 store 的 delta 分支里内联判断**：逻辑会散在事件回调中，无法单测流式中间态，且 finish 的兜底还得再抄一遍切分规则，已放弃。**要求后端在 SSE 里补发开标签 `<think>`**：上游 ChatBI 平台不归本仓库所有，规范不在我们手里，改后端只会把不稳定性挪到契约上，已放弃。**按固定字符数或首个换行切分前缀**：前缀长度随问题变化（实测 117 字符且文本结构不固定），属于猜测，已放弃。**仅修 delta 分支不做 finish 兜底**：没有闭合标签的回复会把整条答案藏进折叠块，是比原 bug 更严重的回归，已放弃。
## Consequences

折叠开启时中间过程完全不进正文，答案气泡从第一帧起就是干净的；折叠关闭时中间过程仍以可展开的思考块展示，信息没有丢失。代价是多了一个 24 行的解析模块和两个测试文件，且 `finish()` 现在对 chatbi 有一次额外的 buffer 重写（O(n) 字符串操作，回复量级无关紧要）。边界：该切分只作用于 `mode === "chatbi"`，kbflow 的 delta 逐字追加逻辑未改动；若上游将来改发开标签 `<think>`，两个函数都通过 `replace(/^<think>/, "")` 剥离，不会重复显示。

