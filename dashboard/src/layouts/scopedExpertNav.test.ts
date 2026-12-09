import { describe, expect, it } from "vitest";

import type { OctopAgent } from "../context/AgentContext";
import {
  chatRouteAgentId,
  scopedExpertAgentId,
  scopedExpertNavIndex,
  scopedExpertNavKey,
} from "./scopedExpertNav";

const agent = (agentId: string, extra: Partial<OctopAgent> = {}): OctopAgent =>
  ({ agent_id: agentId, name: agentId, ...extra }) as OctopAgent;

describe("scopedExpertNavKey", () => {
  it("maps a copy back to the permanent menu that owns its source expert", () => {
    expect(scopedExpertNavKey({ expert_source: "write" })).toBe(
      "onemind-write",
    );
    expect(scopedExpertNavKey({ expert_source: "check" })).toBe(
      "onemind-review",
    );
  });

  it("returns null for experts without a rail menu", () => {
    expect(scopedExpertNavKey({ expert_source: "main" })).toBeNull();
    expect(scopedExpertNavKey({ expert_source: "qa-chat" })).toBeNull();
    expect(scopedExpertNavKey({ expert_source: null })).toBeNull();
    expect(scopedExpertNavKey({})).toBeNull();
    expect(scopedExpertNavKey(null)).toBeNull();
  });
});

describe("scopedExpertAgentId", () => {
  it("returns the copy installed from the matching source expert", () => {
    const agents = [
      agent("write", { expert_source: null }),
      agent("9KZZQ1", { expert_source: "write", pushed_by_user_id: 1 }),
      agent("CNEDHE", { expert_source: "check", pushed_by_user_id: 1 }),
    ];
    expect(scopedExpertAgentId(agents, "onemind-write")).toBe("9KZZQ1");
    expect(scopedExpertAgentId(agents, "onemind-review")).toBe("CNEDHE");
  });

  it("prefers the pushed copy over one the user installed themselves", () => {
    const agents = [
      agent("SELF01", { expert_source: "write" }),
      agent("PUSH01", { expert_source: "write", pushed_by_user_id: 1 }),
    ];
    expect(scopedExpertAgentId(agents, "onemind-write")).toBe("PUSH01");
  });

  it("returns null when the user has no copy of that expert", () => {
    expect(scopedExpertAgentId([agent("main")], "onemind-write")).toBeNull();
    expect(scopedExpertAgentId([], "onemind-review")).toBeNull();
  });
});

describe("scopedExpertNavIndex", () => {
  it("indexes only copies that own a rail menu", () => {
    expect(
      scopedExpertNavIndex([
        agent("main"),
        agent("write"),
        agent("9KZZQ1", { expert_source: "write" }),
        agent("CNEDHE", { expert_source: "check" }),
      ]),
    ).toEqual({ "9KZZQ1": "onemind-write", CNEDHE: "onemind-review" });
  });
});

describe("chatRouteAgentId", () => {
  it("reads the agent segment of a chat route", () => {
    expect(chatRouteAgentId("/chat/9KZZQ1")).toBe("9KZZQ1");
    expect(chatRouteAgentId("/chat/9KZZQ1/thr-1")).toBe("9KZZQ1");
  });

  it("returns null outside chat routes", () => {
    expect(chatRouteAgentId("/chat")).toBeNull();
    expect(chatRouteAgentId("/experts")).toBeNull();
    expect(chatRouteAgentId("/")).toBeNull();
  });
});
