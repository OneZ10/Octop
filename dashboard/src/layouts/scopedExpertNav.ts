import type { OctopAgent } from "../context/AgentContext";

/**
 * Nav keys of the OneMind experts that own a permanent left-rail menu, keyed by
 * the *source* agent a published template was created from.
 *
 * The menu itself never changes: only the agent a menu opens does.
 */
const SOURCE_NAV_KEYS: Record<string, string> = {
  write: "onemind-write",
  check: "onemind-review",
};

/**
 * Nav key of the permanent menu a copy belongs to.
 *
 * `expert_source` is filled by the API for any agent installed from a
 * published template, including the personal copies an administrator pushes to
 * another user. Every other expert (and the source experts themselves) owns no
 * rail menu and returns `null`.
 */
export function scopedExpertNavKey(
  agent: Pick<OctopAgent, "expert_source"> | null | undefined,
): string | null {
  const source = agent?.expert_source;
  if (!source) return null;
  return SOURCE_NAV_KEYS[source] ?? null;
}

/** Agent id of the copy the menu for *navKey* must open, or `null`. */
export function scopedExpertAgentId(
  agents: OctopAgent[],
  navKey: string,
): string | null {
  const copies = agents.filter((agent) => scopedExpertNavKey(agent) === navKey);
  if (copies.length === 0) return null;
  // A pushed copy is the one the administrator sent to this user; prefer it over
  // a copy the user installed from the market themselves.
  const pushed = copies.find((agent) => agent.pushed_by_user_id != null);
  return (pushed ?? copies[0]).agent_id;
}

/** Copy agent id → nav key of the menu that owns it (drives route selection). */
export function scopedExpertNavIndex(
  agents: OctopAgent[],
): Record<string, string> {
  const index: Record<string, string> = {};
  for (const agent of agents) {
    const navKey = scopedExpertNavKey(agent);
    if (navKey) index[agent.agent_id] = navKey;
  }
  return index;
}

/** `/chat/<agentId>(/<threadId>)` → `<agentId>`, otherwise `null`. */
export function chatRouteAgentId(pathname: string): string | null {
  if (!pathname.startsWith("/chat/")) return null;
  const segments = pathname.split("/");
  const agentId = segments[2];
  return agentId ? agentId : null;
}
