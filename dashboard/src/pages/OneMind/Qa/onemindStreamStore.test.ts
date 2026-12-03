import { beforeEach, describe, expect, it, vi } from "vitest";

const streamMock = vi.hoisted(() => vi.fn());

vi.mock("../../../api/modules/onemindChat", () => ({
  streamOnemindChat: streamMock,
}));

import { getState, send, reset } from "./onemindStreamStore";

const settle = async () => {
  for (let i = 0; i < 8; i += 1) await Promise.resolve();
};

const answerOf = (key: string) => {
  const state = getState(key);
  const turn = state?.turns[state.turns.length - 1];
  return turn?.messages.find((m) => m.role === "assistant");
};

describe("onemindStreamStore chatbi settle", () => {
  beforeEach(() => {
    reset("k");
    streamMock.mockReset();
  });

  it("keeps the reasoning prefix inside the thinking block once </think> arrives", async () => {
    streamMock.mockImplementation(async (_m, _b, onEvent) => {
      onEvent({ type: "delta", text: "中间过程</thi" });
      onEvent({ type: "delta", text: "nk>最终答案" });
      onEvent({ type: "done" });
    });

    send("k", "chatbi", "问题");
    await settle();

    const answer = answerOf("k");
    expect(answer?.content).toBe("最终答案");
    expect(answer?.contentBlocks).toEqual([
      { type: "thinking", content: "中间过程" },
      { type: "text", content: "最终答案" },
    ]);
    expect(answer?.status).toBe("done");
  });

  it("promotes the whole buffer to the answer when </think> never arrives", async () => {
    streamMock.mockImplementation(async (_m, _b, onEvent) => {
      onEvent({ type: "delta", text: "没有思考前缀的" });
      onEvent({ type: "delta", text: "直接回答" });
      onEvent({ type: "done" });
    });

    send("k", "chatbi", "问题");
    await settle();

    const answer = answerOf("k");
    expect(answer?.content).toBe("没有思考前缀的直接回答");
    expect(answer?.contentBlocks).toEqual([
      { type: "text", content: "没有思考前缀的直接回答" },
    ]);
  });
});
