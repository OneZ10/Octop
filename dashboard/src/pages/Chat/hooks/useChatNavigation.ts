import { useEffect, useLayoutEffect, useRef } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { octopThreadsApi } from "../../../api/modules/octopThreads";
import { octopAgentsApi } from "../../../api/modules/octopAgents";
import * as chatStore from "./chatStore";
import {
  pickPreferredSession,
  isPendingThread,
  clearPendingThread,
  type Session,
  type ThreadProbeResult,
} from "./useSessions";
import { EMPTY_CHAT_SESSION_KEY } from "../constants";
import { HISTORY_RAIL_STATE } from "../../../layouts/sidebarHistoryNav";

/**
 * Options for a replace-navigation inside the chat route.
 *
 * keepHistory re-applies the 历史对话 entry flag: the sidebar reads that flag
 * from the location state, so a URL rewrite that dropped it would light the
 * scoped menu of whichever expert happens to be active instead of keeping
 * 历史对话 selected.
 */
function railReplaceOptions(keepHistory: boolean) {
  return keepHistory
    ? { replace: true, state: HISTORY_RAIL_STATE }
    : { replace: true };
}

interface UseChatNavigationParams {
  routeAgentId: string | undefined;
  threadId: string | undefined;
  resolvedAgentId: string | null | undefined;
  activeThreadId: string | null;
  sessions: Session[];
  sessionsLoading: boolean;
  prefillInputRef: React.MutableRefObject<string>;
  loadHistory: (threadId: string) => Promise<void>;
  clearMessages: () => void;
  ensureThreadInList: (threadId: string) => Promise<ThreadProbeResult>;
  fetchSessions: (activeId?: string) => Promise<Session[]>;
  refreshAgents: (opts?: { silent?: boolean }) => Promise<void>;
  /** True when the chat route was entered from the 历史对话 rail. */
  historyRail?: boolean;
}

export function useChatNavigation({
  routeAgentId,
  threadId,
  resolvedAgentId,
  activeThreadId,
  sessions,
  sessionsLoading,
  prefillInputRef,
  loadHistory,
  clearMessages,
  ensureThreadInList,
  fetchSessions,
  refreshAgents,
  historyRail = false,
}: UseChatNavigationParams) {
  const navigate = useNavigate();
  const location = useLocation();
  // One-shot blank-chat intent from minimal nav "+" on non-chat routes.
  const preferEmptyChatRef = useRef(false);

  useLayoutEffect(() => {
    if (!(location.state as { newChat?: boolean } | null)?.newChat) return;
    preferEmptyChatRef.current = true;
    navigate(location.pathname, { replace: true, state: null });
  }, [location.state, navigate, location.pathname]);

  useEffect(() => {
    if (!resolvedAgentId) return;
    if (activeThreadId) {
      if (isPendingThread(activeThreadId)) return;
      void loadHistory(activeThreadId);
    } else {
      const emptySnap = chatStore.getSnapshot(EMPTY_CHAT_SESSION_KEY);
      if (emptySnap.messages.length === 0 && !emptySnap.isStreaming) {
        clearMessages();
      }
    }
  }, [activeThreadId, resolvedAgentId, loadHistory, clearMessages]);

  const markedAgentReadRef = useRef<string | null>(null);
  useEffect(() => {
    if (!resolvedAgentId) return;
    if (markedAgentReadRef.current === resolvedAgentId) return;
    markedAgentReadRef.current = resolvedAgentId;
    void octopAgentsApi
      .markRead(resolvedAgentId)
      .then(() => refreshAgents({ silent: true }))
      .catch(() => {});
  }, [resolvedAgentId, refreshAgents]);

  useEffect(() => {
    const refreshBadges = () => void refreshAgents({ silent: true });
    refreshBadges();
    const intervalId = window.setInterval(refreshBadges, 10_000);
    const onVisibility = () => {
      if (document.visibilityState === "visible") refreshBadges();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [refreshAgents]);

  useEffect(() => {
    return chatStore.onStreamEvent((event) => {
      if (
        event.kind === "streamEnd" &&
        event.sessionId === (activeThreadId ?? "")
      ) {
        void fetchSessions(activeThreadId ?? undefined);
      }
    });
  }, [activeThreadId, fetchSessions]);

  // A proactive run (cron) created or wrote to a thread outside the chat socket:
  // refresh the list — and the open thread's history — without a page reload.
  useEffect(() => {
    return chatStore.onSessionEvent((event) => {
      if (event.kind !== "sessionsChanged") return;
      if (event.agentId && resolvedAgentId && event.agentId !== resolvedAgentId)
        return;
      void fetchSessions(activeThreadId ?? undefined);
      if (!activeThreadId || event.sessionId !== activeThreadId) return;
      chatStore.invalidateHistory(activeThreadId);
      void loadHistory(activeThreadId);
    });
  }, [activeThreadId, resolvedAgentId, fetchSessions, loadHistory]);

  const initialNavDone = useRef<string | null>(null);
  const chatUrlStateRef = useRef<{ agentId?: string; threadId?: string }>({});

  useEffect(() => {
    const prev = chatUrlStateRef.current;
    if (
      routeAgentId &&
      prev.agentId &&
      prev.agentId !== routeAgentId &&
      threadId &&
      threadId === prev.threadId
    ) {
      initialNavDone.current = null;
      navigate(`/chat/${routeAgentId}`, railReplaceOptions(historyRail));
      clearMessages();
    }
    chatUrlStateRef.current = { agentId: routeAgentId, threadId };
  }, [routeAgentId, threadId, navigate, clearMessages, historyRail]);

  useEffect(() => {
    if (sessionsLoading || prefillInputRef.current) return;
    const agent = resolvedAgentId;
    if (!agent) return;
    // OneMind direct experts own their threads; never auto-pick a native one.
    if (agent === "qa-chat" || agent === "bi-chat") return;
    // C10: write/check menus land on a fresh chat; history stays clickable.
    if (agent === "write" || agent === "check") return;
    if (threadId) {
      initialNavDone.current = agent;
      return;
    }
    if (initialNavDone.current === agent) return;
    initialNavDone.current = agent;
    if (preferEmptyChatRef.current) {
      preferEmptyChatRef.current = false;
      return;
    }
    // A bare /chat (no agent in the URL) is the 历史对话 menu: the rewrite
    // below only restores the last used expert, so it must keep that menu
    // selected instead of claiming the expert's own scoped menu.
    const fromHistoryMenu = !routeAgentId || historyRail;
    if (sessions.length > 0) {
      const preferred = pickPreferredSession(sessions);
      if (preferred) {
        void octopThreadsApi.rebind(agent, preferred.id).catch(() => {});
        navigate(
          `/chat/${agent}/${preferred.id}`,
          railReplaceOptions(fromHistoryMenu),
        );
      }
    } else if (!routeAgentId) {
      navigate(`/chat/${agent}`, railReplaceOptions(fromHistoryMenu));
    }
  }, [
    sessions,
    sessionsLoading,
    threadId,
    resolvedAgentId,
    routeAgentId,
    navigate,
    prefillInputRef,
    historyRail,
  ]);

  const ensureThreadAttemptRef = useRef<string | null>(null);
  useEffect(() => {
    ensureThreadAttemptRef.current = null;
  }, [resolvedAgentId]);

  useEffect(() => {
    if (!resolvedAgentId || !threadId || sessionsLoading) return;
    if (resolvedAgentId === "qa-chat" || resolvedAgentId === "bi-chat") return;
    if (isPendingThread(threadId)) {
      if (sessions.some((s) => s.id === threadId)) {
        clearPendingThread(threadId);
      }
      return;
    }
    if (sessions.some((s) => s.id === threadId)) {
      ensureThreadAttemptRef.current = null;
      return;
    }
    // Thread missing from the visible page (or list is empty after load).
    // Probe the API — only rewrite the URL when the probe confirms absence.
    // Do not treat a still-loading / failed list as "deleted".
    const attemptKey = `${resolvedAgentId}:${threadId}`;
    if (ensureThreadAttemptRef.current === attemptKey) {
      return;
    }
    ensureThreadAttemptRef.current = attemptKey;
    void ensureThreadInList(threadId).then((result) => {
      if (ensureThreadAttemptRef.current !== attemptKey) return;
      // Only rewrite when the probe confirms absence — keep URL on found/unknown.
      if (result !== "missing") return;
      const preferred = pickPreferredSession(sessions);
      if (preferred) {
        void octopThreadsApi
          .rebind(resolvedAgentId, preferred.id)
          .catch(() => {});
        navigate(
          `/chat/${resolvedAgentId}/${preferred.id}`,
          railReplaceOptions(historyRail),
        );
      } else {
        navigate(`/chat/${resolvedAgentId}`, railReplaceOptions(historyRail));
      }
    });
  }, [
    resolvedAgentId,
    threadId,
    sessions,
    sessionsLoading,
    navigate,
    ensureThreadInList,
    historyRail,
  ]);

  const resetNavForAgentSwitch = () => {
    initialNavDone.current = null;
    ensureThreadAttemptRef.current = null;
    preferEmptyChatRef.current = false;
  };

  const markInitialNavDone = (agentId: string) => {
    initialNavDone.current = agentId;
  };

  return { resetNavForAgentSwitch, markInitialNavDone };
}
