import ScopedExpertRedirect from "../ScopedExpertRedirect";

/**
 * 智能编写 menu: opens the viewer's own write expert.
 *
 * The shared write expert is the fallback; users an administrator pushed a
 * personal copy to open that copy instead.
 */
export default function OneMindWritePage() {
  return (
    <ScopedExpertRedirect navKey="onemind-write" fallbackAgentId="write" />
  );
}
