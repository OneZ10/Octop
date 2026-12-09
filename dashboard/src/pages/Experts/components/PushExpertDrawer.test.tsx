// dashboard/src/pages/Experts/components/PushExpertDrawer.test.tsx
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PushExpertDrawer from "./PushExpertDrawer";
import type {
  ExpertPushResult,
  PublishedExpert,
} from "../../../api/modules/publishedExperts";

const { push, listPushes, toast } = vi.hoisted(() => ({
  push: vi.fn(),
  listPushes: vi.fn(),
  toast: { success: vi.fn(), info: vi.fn(), warning: vi.fn(), error: vi.fn() },
}));

vi.mock("../../../api/request", () => ({
  request: vi.fn(async () => []),
}));

vi.mock("../../../api/modules/publishedExperts", () => ({
  publishedExpertsApi: {
    push: (...args: unknown[]) => push(...args),
    listPushes: (...args: unknown[]) => listPushes(...args),
  },
}));

vi.mock("../../../api/modules/userRoles", () => ({
  userRolesApi: { list: vi.fn(async () => []) },
}));

vi.mock("../../../api/modules/userGroups", () => ({
  userGroupsApi: { list: vi.fn(async () => []) },
}));

vi.mock("@/utils/antdMessage", () => ({ message: toast }));

// The shared setup stubs t() to the raw key. Rendering the real zh bundle here
// also proves the push strings exist and interpolate as intended.
vi.mock("react-i18next", async () => {
  const bundle = (await import("../../../locales/zh.json")).default as Record<
    string,
    unknown
  >;
  const lookup = (key: string): string => {
    let node: unknown = bundle;
    for (const part of key.split(".")) {
      if (typeof node !== "object" || node === null) return key;
      node = (node as Record<string, unknown>)[part];
    }
    return typeof node === "string" ? node : key;
  };
  const interpolate = (template: string, options?: Record<string, unknown>) =>
    options
      ? template.replace(/\{\{(\w+)\}\}/g, (match, name: string) =>
          name in options ? String(options[name]) : match,
        )
      : template;
  return {
    useTranslation: () => ({
      t: (key: string, options?: Record<string, unknown>) =>
        interpolate(lookup(key), options),
      i18n: {
        language: "zh",
        changeLanguage: () => Promise.resolve(),
        exists: () => true,
      },
    }),
    Trans: ({ children }: { children?: React.ReactNode }) => children,
  };
});

const expert = { id: "exp1", name: "Teacher" } as unknown as PublishedExpert;

function result(overrides: Partial<ExpertPushResult> = {}): ExpertPushResult {
  return {
    published_expert_id: "exp1",
    audience: "all",
    counts: { created: 0, updated: 0, skipped: 0, failed: 0 },
    outcomes: [],
    excluded: { self: 0, already_pushed: [], disabled: 0 },
    ...overrides,
  };
}

function renderDrawer() {
  return render(
    <PushExpertDrawer
      open
      expert={expert}
      onClose={() => {}}
      onPushed={() => {}}
    />,
  );
}

async function clickPush() {
  const buttons = await screen.findAllByRole("button");
  // antd inserts a space between two CJK characters: "推 送".
  const target = buttons.find((b) =>
    /^推\s*送$/.test(b.textContent?.trim() ?? ""),
  );
  if (!target)
    console.log(
      "BUTTONS",
      buttons.map((b) => b.textContent),
    );
  expect(target).toBeDefined();
  await userEvent.click(target!);
}

describe("PushExpertDrawer", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listPushes.mockResolvedValue([]);
  });

  it("推送后即使没有任何新建或更新也刷新推送记录", async () => {
    push.mockResolvedValue(
      result({ excluded: { self: 1, already_pushed: [], disabled: 0 } }),
    );
    renderDrawer();
    await clickPush();

    await waitFor(() => expect(listPushes).toHaveBeenCalled());
    expect(toast.info).toHaveBeenCalled();
  });

  it("在结果里逐条列出每个接收者的结果与失败原因", async () => {
    push.mockResolvedValue(
      result({
        counts: { created: 1, updated: 0, skipped: 0, failed: 1 },
        outcomes: [
          {
            user_id: 2,
            username: "alice",
            action: "created",
            push_id: "p1",
            agent_id: "a1",
            detail: "",
          },
          {
            user_id: 3,
            username: "bob",
            action: "failed",
            push_id: "",
            agent_id: "",
            detail: "agent name taken",
          },
        ],
      }),
    );
    renderDrawer();
    await clickPush();

    expect(await screen.findByText("alice：已安装")).toBeTruthy();
    expect(screen.getByText("bob：失败（agent name taken）")).toBeTruthy();
    expect(toast.warning).toHaveBeenCalled();
  });

  it("说明全部已持有模板时为何没有变化", async () => {
    push.mockResolvedValue(
      result({
        excluded: {
          self: 1,
          already_pushed: [{ user_id: 2, username: "alice" }],
          disabled: 0,
        },
      }),
    );
    renderDrawer();
    await clickPush();

    expect(await screen.findByText(/已持有该模板/)).toBeTruthy();
    expect(
      screen.getByText("已跳过：你自己（模板归属人，无需接收副本）"),
    ).toBeTruthy();
  });

  it("把历史上失败的推送行显示为可重试的失败记录", async () => {
    listPushes.mockResolvedValue([
      {
        push_id: "p1",
        published_expert_id: "exp1",
        target_user_id: 3,
        target_username: "bob",
        agent_id: "",
        agent_name: "",
        status: "failed",
        pushed_by: 1,
        pushed_at: 0,
        updated_at: 0,
        source_updated_at: null,
        error: "agent name taken",
      },
    ]);
    renderDrawer();

    expect(await screen.findByText("bob")).toBeTruthy();
    expect(screen.getByText("失败原因：agent name taken")).toBeTruthy();
  });
});
