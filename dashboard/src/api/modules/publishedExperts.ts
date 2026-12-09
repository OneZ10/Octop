import { request } from "../request";
import type { AgentRuntimeApiFields } from "../../utils/agentRuntimeConfig";

export interface PublishedExpert {
  id: string;
  slug: string;
  name: string;
  description: string;
  created_by: string;
  creator_username: string | null;
  source_agent_id: string | null;
  icon_name: string | null;
  icon_url?: string | null;
  color: string | null;
  skill_count?: number;
  created_at: string;
  updated_at: string;
  welcome_message?: { zh?: string; en?: string };
  quick_prompts?: {
    title?: { zh?: string; en?: string };
    description?: { zh?: string; en?: string };
    prompt?: { zh?: string; en?: string };
    color?: string;
    icon_name?: string | null;
  }[];
}

export interface PublishExpertBody {
  name: string;
  description?: string;
  slug?: string;
  welcome_message?: { zh?: string; en?: string };
}

export type RefreshPublishedExpertBody = PublishExpertBody;

export interface InstallPublishedExpertBody extends AgentRuntimeApiFields {
  name: string;
  description?: string;
  providers?: string[];
  default_model?: string;
  backend?: Record<string, unknown>;
  skill_package_ids?: string[];
  knowledge_base_ids?: string[];
  mcp_servers?: string[];
  color?: string;
  welcome_message?: string;
  compaction?: {
    enabled?: boolean | null;
    trigger_fraction?: number | null;
    keep_fraction?: number | null;
    trim_tokens?: number | null;
  } | null;
  enable_trajectory?: boolean;
  file_overrides?: { name: string; content: string }[];
  omit_files?: string[];
  hub_skills?: {
    skill_name: string;
    display_name?: string;
    icon_url?: string;
    label?: { zh?: string; en?: string };
    summary?: { zh?: string; en?: string };
  }[];
  copy_skills?: { agent_id: string; slug: string }[];
  visibility?: "owner" | "all" | "groups";
  group_ids?: string[];
  quick_prompts?: {
    title: { zh?: string; en?: string };
    description: { zh?: string; en?: string };
    prompt: { zh?: string; en?: string };
    color?: string;
    icon_name?: string | null;
  }[];
}

export interface InstalledPublishedExpert {
  agent_id: string;
  name: string;
  description: string | null;
  state: string;
  published_expert_id: string;
  bootstrap_pending: boolean;
  hub_skill_errors?: string[];
  copy_skill_errors?: string[];
}

export type ExpertPushAudience = "user" | "role" | "group" | "all";

export interface PushPublishedExpertBody {
  audience: ExpertPushAudience;
  user_ids?: number[];
  role?: string;
  group_id?: string;
  include_already_pushed?: boolean;
}

export interface ExpertPushOutcome {
  user_id: number;
  username: string;
  action: "created" | "updated" | "skipped" | "failed";
  push_id: string;
  agent_id: string;
  detail: string;
}

/** Candidates a push batch left out, so an empty result can be explained. */
export interface ExpertPushExcluded {
  self: number;
  already_pushed: { user_id: number; username: string }[];
  disabled: number;
}

export interface ExpertPushResult {
  published_expert_id: string;
  audience: ExpertPushAudience;
  counts: { created: number; updated: number; skipped: number; failed: number };
  outcomes: ExpertPushOutcome[];
  excluded: ExpertPushExcluded;
}

export type ExpertPushStatus =
  | "pending"
  | "installed"
  | "outdated"
  | "updating"
  | "failed"
  | "disabled"
  | "archived"
  | "source_removed";

export interface ExpertPushRow {
  push_id: string;
  published_expert_id: string;
  target_user_id: number;
  target_username: string;
  agent_id: string;
  agent_name: string;
  status: ExpertPushStatus;
  pushed_by: number;
  pushed_at: number;
  updated_at: number;
  source_updated_at: number | null;
  error: string | null;
}

const publishedPath = (expertId: string) =>
  `/experts/published/${encodeURIComponent(expertId)}`;

export const publishedExpertsApi = {
  list: () => request<PublishedExpert[]>("/experts/published"),

  publish: (agentId: string, body: PublishExpertBody) =>
    request<PublishedExpert>(
      `/agents/${encodeURIComponent(agentId)}/publish-expert`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),

  refresh: (expertId: string, body?: RefreshPublishedExpertBody) =>
    request<PublishedExpert>(`${publishedPath(expertId)}/refresh`, {
      method: "POST",
      body: body ? JSON.stringify(body) : undefined,
    }),

  unpublish: (expertId: string) =>
    request<void>(publishedPath(expertId), { method: "DELETE" }),

  install: (expertId: string, body: InstallPublishedExpertBody) =>
    request<InstalledPublishedExpert>(`${publishedPath(expertId)}/install`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  push: (expertId: string, body: PushPublishedExpertBody) =>
    request<ExpertPushResult>(`${publishedPath(expertId)}/push`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listPushes: (expertId: string) =>
    request<ExpertPushRow[]>(`${publishedPath(expertId)}/pushes`),

  setPushDisabled: (pushId: string, disabled: boolean) =>
    request<{ push_id: string; agent_id: string; status: ExpertPushStatus }>(
      `/expert-pushes/${encodeURIComponent(pushId)}/disabled`,
      { method: "PATCH", body: JSON.stringify({ disabled }) },
    ),

  archivePush: (pushId: string) =>
    request<{ push_id: string; status: ExpertPushStatus }>(
      `/expert-pushes/${encodeURIComponent(pushId)}/archive`,
      { method: "POST" },
    ),
};
