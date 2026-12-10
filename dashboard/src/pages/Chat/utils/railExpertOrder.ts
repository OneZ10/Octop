/**
 * Expert order in the 历史对话 rail.
 *
 * The OneMind rail experts keep a fixed, product-defined order — 知识库问答,
 * 智能问数, 智能编写, 智能审核 — instead of the pin/recent sort used for every
 * other expert. Anything added later keeps the normal order behind them.
 *
 * The rail holds a viewer's own copies of these experts (a pushed 智能编写 copy
 * lives under /chat/<copy id>), so a copy is recognised by its source expert
 * (`expert_source`, reported by /api/agents) as well as by the canonical id.
 */

/** Canonical rail agent ids, in the order the 历史对话 rail must show them. */
export const RAIL_EXPERT_ORDER: readonly string[] = [
  "qa-chat",
  "bi-chat",
  "write",
  "check",
];

type RailSortableExpert = {
  agent_id: string;
  expert_source?: string | null;
};

/**
 * 0-based rail position of an expert, or null when it is not a rail expert.
 * A pushed copy ranks where its source expert ranks.
 */
export function railExpertRank(
  agent: RailSortableExpert | null | undefined,
): number | null {
  if (!agent) return null;
  const id = agent.agent_id;
  const direct = RAIL_EXPERT_ORDER.indexOf(id);
  if (direct >= 0) return direct;
  const source = agent.expert_source;
  if (!source) return null;
  const viaSource = RAIL_EXPERT_ORDER.indexOf(source);
  return viaSource >= 0 ? viaSource : null;
}

/**
 * Rail order applied on its own (no pin/recent sort behind it), for navs that
 * keep the caller-provided order. Non-rail experts keep their relative order.
 */
export function sortByRailExpertOrder<T extends RailSortableExpert>(
  agents: readonly T[],
): T[] {
  return [...agents].sort((a, b) => {
    const aRank = railExpertRank(a);
    const bRank = railExpertRank(b);
    if (aRank === bRank) return 0;
    if (aRank == null) return 1;
    if (bRank == null) return -1;
    return aRank - bRank;
  });
}
