import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import OnemindTitleBar from "./OnemindTitleBar";
import styles from "../../Chat/index.module.less";

const baseProps = {
  title: "监理公司PPT编写计划",
  editing: false,
  draft: "",
  pinned: false,
  canEdit: true,
  onBeginEdit: vi.fn(),
  onDraftChange: vi.fn(),
  onCommitEdit: vi.fn(),
  onCancelEdit: vi.fn(),
  onTogglePin: vi.fn(),
  onDelete: vi.fn(),
  collapseThinking: false,
  onToggleCollapseThinking: vi.fn(),
};

describe("OnemindTitleBar", () => {
  it("会话名称右侧只有和原生对话一致的编辑与更多按钮", () => {
    render(<OnemindTitleBar {...baseProps} />);

    const heading = screen.getByRole("heading", {
      name: "监理公司PPT编写计划",
    });
    const edit = screen.getByRole("button", { name: "common.edit" });
    const more = screen.getByRole("button", { name: "更多" });
    const actions = edit.parentElement;

    expect(heading).toHaveClass(styles.chatTitleText);
    expect(heading.closest(`.${styles.chatTitleHeading}`)).not.toBeNull();
    expect(actions).toHaveClass(styles.chatTitleActions);
    expect(actions).toContainElement(more);
    expect(actions?.parentElement).toHaveClass(styles.chatTitleCluster);
    expect(actions?.children).toHaveLength(2);
    expect(heading.compareDocumentPosition(actions as Node)).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });

  it("空标题回落到新建会话文案并保留置顶标记", () => {
    render(<OnemindTitleBar {...baseProps} title="" pinned />);
    expect(
      screen.getByRole("heading", { name: "onemind.chat.newChat" }),
    ).toBeInTheDocument();
    expect(
      document.querySelector(`.${styles.chatTitlePinMark}`),
    ).not.toBeNull();
  });

  it("编辑态渲染输入框，回车提交，Esc 取消", async () => {
    const user = userEvent.setup();
    const onCommitEdit = vi.fn();
    const onCancelEdit = vi.fn();
    const { rerender } = render(
      <OnemindTitleBar
        {...baseProps}
        editing
        draft="新名字"
        onCommitEdit={onCommitEdit}
        onCancelEdit={onCancelEdit}
      />,
    );
    const input = screen.getByDisplayValue("新名字");
    await user.type(input, "{Enter}");
    expect(onCommitEdit).toHaveBeenCalled();

    rerender(
      <OnemindTitleBar
        {...baseProps}
        editing
        draft="新名字"
        onCommitEdit={onCommitEdit}
        onCancelEdit={onCancelEdit}
      />,
    );
    await user.type(screen.getByDisplayValue("新名字"), "{Escape}");
    expect(onCancelEdit).toHaveBeenCalled();
  });

  it("样式沿用原生标题栏的悬浮显现规则", () => {
    const css = readFileSync(
      resolve(__dirname, "../../Chat/index.module.less"),
      "utf8",
    );
    expect(css).toMatch(/\.chatTitleActions[\s\S]*?opacity:\s*0/);
    expect(css).toMatch(/\.chatTitleLeft:hover \.chatTitleActions/);
  });
});
