import { useMemo } from "react";

import { useAgent } from "../context/AgentContext";
import { scopedExpertNavIndex } from "../layouts/scopedExpertNav";

/**
 * Copy agent id → nav key of the permanent menu that owns it.
 *
 * Memoized on the agent list so route selection, the sidebar and the
 * 历史对话 guard all agree on which copies are scoped surfaces.
 */
export function useScopedExpertNavIndex(): Record<string, string> {
  const { agents } = useAgent();
  return useMemo(() => scopedExpertNavIndex(agents), [agents]);
}
