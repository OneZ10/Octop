import { Navigate } from "react-router-dom";

import BrandLoading from "../../components/BrandLoading";
import { useAgent } from "../../context/AgentContext";
import { scopedExpertAgentId } from "../../layouts/scopedExpertNav";

interface ScopedExpertRedirectProps {
  /** Permanent rail menu this page backs, e.g. "onemind-write". */
  navKey: string;
  /**
   * Expert the menu opened before per-user copies existed (the shared expert of
   * the same name). Kept as the fallback so administrators and users without a
   * copy keep the previous behaviour.
   */
  fallbackAgentId: string;
}

/**
 * Open this menu on the agent the viewer actually owns.
 *
 * 智能编写 / 智能审核 are permanent rail menus, but the expert behind them is
 * per user: an administrator can push a personal copy of the write or check
 * expert to somebody, and that copy — not the publisher's own expert — is what
 * the menu must open. The copy is recognised by the source template it was
 * installed from, so no extra request is needed beyond the agent list.
 */
export default function ScopedExpertRedirect({
  navKey,
  fallbackAgentId,
}: ScopedExpertRedirectProps) {
  const { agents, loading } = useAgent();
  // Wait for the first agent fetch: redirecting early would land a user with a
  // copy on the publisher's expert and keep them there.
  if (loading) return <BrandLoading />;
  const agentId = scopedExpertAgentId(agents, navKey) ?? fallbackAgentId;
  return <Navigate to={`/chat/${agentId}`} replace />;
}
