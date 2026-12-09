import { describe, expect, it } from "vitest";
import { preserveChatOnHistoryNav } from "./sidebarHistoryNav";

describe("preserveChatOnHistoryNav", () => {
  it("keeps the URL when clicking 历史对话 inside an open conversation", () => {
    expect(preserveChatOnHistoryNav("/chat/qa-chat/thr-1", "/chat")).toBe(true);
    expect(preserveChatOnHistoryNav("/chat/main/thr-1", "/chat")).toBe(true);
    expect(preserveChatOnHistoryNav("/chat/bi-chat", "/chat")).toBe(true);
  });

  it("navigates to /chat from the scoped 智能编写 / 智能审核 menus", () => {
    expect(preserveChatOnHistoryNav("/chat/write", "/chat")).toBe(false);
    expect(preserveChatOnHistoryNav("/chat/write/thr-1", "/chat")).toBe(false);
    expect(preserveChatOnHistoryNav("/chat/check", "/chat")).toBe(false);
    expect(preserveChatOnHistoryNav("/chat/check/thr-1", "/chat")).toBe(false);
  });

  it("keeps the URL for scoped threads that were opened from history", () => {
    // The history flag marks a 智能编写 / 智能审核 thread reached through the
    // history rail: the 历史对话 menu is already selected, so clicking it again
    // must not drop the open conversation.
    expect(preserveChatOnHistoryNav("/chat/write/thr-1", "/chat", true)).toBe(
      true,
    );
    expect(preserveChatOnHistoryNav("/chat/check/thr-1", "/chat", true)).toBe(
      true,
    );
  });

  it("still navigates to /chat from a bare scoped surface", () => {
    expect(preserveChatOnHistoryNav("/chat/write", "/chat", true)).toBe(false);
    expect(preserveChatOnHistoryNav("/chat/check", "/chat", true)).toBe(false);
  });

  it("navigates to /chat from a pushed copy of a rail expert", () => {
    // A pushed copy lives at /chat/<copy id>; it is the same scoped surface as
    // /chat/write, so the 历史对话 menu must still leave it.
    const copies = { "9KZZQ1": "onemind-write", CNEDHE: "onemind-review" };
    expect(
      preserveChatOnHistoryNav("/chat/9KZZQ1", "/chat", false, copies),
    ).toBe(false);
    expect(
      preserveChatOnHistoryNav("/chat/9KZZQ1/thr-1", "/chat", false, copies),
    ).toBe(false);
    // A copy thread opened from the history rail keeps the conversation.
    expect(
      preserveChatOnHistoryNav("/chat/CNEDHE/thr-1", "/chat", true, copies),
    ).toBe(true);
    // Other experts are untouched by the index.
    expect(
      preserveChatOnHistoryNav("/chat/main/thr-1", "/chat", false, copies),
    ).toBe(true);
  });

  it("does not preserve outside /chat/<agent> paths or for other targets", () => {
    expect(preserveChatOnHistoryNav("/chat", "/chat")).toBe(false);
    expect(preserveChatOnHistoryNav("/experts", "/chat")).toBe(false);
    expect(preserveChatOnHistoryNav("/chat/write", "/experts")).toBe(false);
  });
});
