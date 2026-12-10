import { describe, expect, it } from "vitest";
import {
  RAIL_EXPERT_ORDER,
  railExpertRank,
  sortByRailExpertOrder,
} from "./railExpertOrder";
import { sortExpertsByPin } from "./pinnedExpertsPrefs";

type Expert = {
  id: number;
  agent_id: string;
  expert_source?: string | null;
  last_active?: number | null;
};

describe("railExpertOrder", () => {
  it("keeps the documented rail order", () => {
    expect(RAIL_EXPERT_ORDER).toEqual(["qa-chat", "bi-chat", "write", "check"]);
  });

  it("ranks rail experts by id and pushed copies by their source", () => {
    expect(railExpertRank({ agent_id: "qa-chat" })).toBe(0);
    expect(railExpertRank({ agent_id: "bi-chat" })).toBe(1);
    expect(railExpertRank({ agent_id: "write" })).toBe(2);
    expect(railExpertRank({ agent_id: "check" })).toBe(3);
    // A pushed 智能编写 copy lives under its own id but ranks as write.
    expect(railExpertRank({ agent_id: "9KZZQ1", expert_source: "write" })).toBe(
      2,
    );
    expect(railExpertRank({ agent_id: "C4SWHY", expert_source: "check" })).toBe(
      3,
    );
  });

  it("returns null for experts outside the rail order", () => {
    expect(railExpertRank({ agent_id: "main" })).toBeNull();
    expect(
      railExpertRank({ agent_id: "mine", expert_source: "main" }),
    ).toBeNull();
    expect(railExpertRank({ agent_id: "x", expert_source: null })).toBeNull();
    expect(railExpertRank(null)).toBeNull();
  });

  it("sorts rail experts first and leaves the rest in their own order", () => {
    const agents: Expert[] = [
      { id: 9, agent_id: "mine" },
      { id: 8, agent_id: "CNEDHE", expert_source: "write" },
      { id: 7, agent_id: "check" },
      { id: 6, agent_id: "bi-chat" },
      { id: 5, agent_id: "qa-chat" },
      { id: 4, agent_id: "helper" },
    ];
    expect(sortByRailExpertOrder(agents).map((a) => a.agent_id)).toEqual([
      "qa-chat",
      "bi-chat",
      "CNEDHE",
      "check",
      "mine",
      "helper",
    ]);
  });

  it("outranks the pin/recent order when passed to sortExpertsByPin", () => {
    const agents: Expert[] = [
      { id: 4, agent_id: "mine", last_active: 900 },
      { id: 3, agent_id: "check" },
      { id: 2, agent_id: "bi-chat" },
      { id: 1, agent_id: "qa-chat" },
    ];
    expect(
      sortExpertsByPin(agents, ["mine"], "recent", railExpertRank).map(
        (a) => a.agent_id,
      ),
    ).toEqual(["qa-chat", "bi-chat", "check", "mine"]);
  });
});
