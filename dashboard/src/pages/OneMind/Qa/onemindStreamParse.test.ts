import { describe, expect, it } from "vitest";
import { finalizeChatbiStream, splitChatbiStream } from "./onemindStreamParse";

describe("splitChatbiStream", () => {
  it("keeps the streaming prefix out of the answer before </think> arrives", () => {
    const { think, answer } = splitChatbiStream("正在读取参考文件...");
    expect(think).toBe("正在读取参考文件...");
    expect(answer).toBe("");
  });

  it("splits reasoning from the answer at the closing tag", () => {
    const raw =
      "意图识别中...\n已完成业务知识检索：命中 SQL样例 1 条。\n</think>\n\n根据查询结果，共 3 个项目。";
    const { think, answer } = splitChatbiStream(raw);
    expect(think).toBe(
      "意图识别中...\n已完成业务知识检索：命中 SQL样例 1 条。\n",
    );
    expect(think).not.toContain("</think>");
    expect(answer.trim()).toBe("根据查询结果，共 3 个项目。");
    expect(answer).not.toContain("意图识别");
  });

  it("strips an opening think tag when one is sent", () => {
    const { think, answer } = splitChatbiStream("<think>思考中");
    expect(think).toBe("思考中");
    expect(answer).toBe("");
  });

  it("yields an empty answer when only the closing tag has arrived", () => {
    const { think, answer } = splitChatbiStream("过程</think>");
    expect(think).toBe("过程");
    expect(answer).toBe("");
  });

  it("promotes a reply that never sent </think> to the answer on settle", () => {
    const { think, answer } = finalizeChatbiStream("没有思考前缀的直接回答");
    expect(think).toBe("");
    expect(answer).toBe("没有思考前缀的直接回答");
  });

  it("keeps the split once the closing tag is present on settle", () => {
    const { think, answer } = finalizeChatbiStream("过程</think>答案");
    expect(think).toBe("过程");
    expect(answer).toBe("答案");
  });
});
