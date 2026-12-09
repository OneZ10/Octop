import ScopedExpertRedirect from "../ScopedExpertRedirect";

/**
 * 智能审核 menu: opens the viewer's own check expert.
 *
 * The shared check expert is the fallback; users an administrator pushed a
 * personal copy to open that copy instead.
 */
export default function OneMindReviewPage() {
  return (
    <ScopedExpertRedirect navKey="onemind-review" fallbackAgentId="check" />
  );
}
