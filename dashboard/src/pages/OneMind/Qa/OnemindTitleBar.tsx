import { Dropdown, Switch } from "antd";
import type { MenuProps } from "antd";
import { MoreVertical, Pencil, Pin, PinOff, Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import cx from "classnames";
import { isImeComposing } from "../../../utils/ime";
import chatStyles from "../../Chat/index.module.less";

/**
 * OneMind title bar. Mirrors the native ChatTitleBar structure (heading +
 * hover-revealed pencil / "more" actions, no extra always-on buttons) so the
 * OneMind surfaces read as the same conversation chrome as every other expert.
 */
export default function OnemindTitleBar({
  title,
  editing,
  draft,
  pinned,
  canEdit,
  sideSlot,
  onBeginEdit,
  onDraftChange,
  onCommitEdit,
  onCancelEdit,
  onTogglePin,
  onDelete,
  collapseThinking,
  onToggleCollapseThinking,
}: {
  title: string;
  editing: boolean;
  draft: string;
  pinned: boolean;
  canEdit: boolean;
  sideSlot?: ReactNode;
  onBeginEdit: () => void;
  onDraftChange: (value: string) => void;
  onCommitEdit: () => void;
  onCancelEdit: () => void;
  onTogglePin: () => void;
  onDelete: () => void;
  collapseThinking: boolean;
  onToggleCollapseThinking: () => void;
}) {
  const { t } = useTranslation();
  const [moreOpen, setMoreOpen] = useState(false);

  const menuItems: MenuProps["items"] = [
    {
      key: "collapse-thinking",
      label: t("chat.collapseThinking"),
      title: t("chat.collapseThinkingHint"),
      icon: (
        <Switch
          size="small"
          checked={collapseThinking}
          tabIndex={-1}
          aria-label={t("chat.collapseThinking")}
        />
      ),
      onClick: () => onToggleCollapseThinking(),
    },
    { type: "divider" },
    {
      key: "pin",
      label: pinned ? t("chat.unpin", "取消置顶") : t("chat.pin", "置顶"),
      icon: pinned ? <PinOff size={14} /> : <Pin size={14} />,
      disabled: !canEdit,
      onClick: () => onTogglePin(),
    },
    {
      key: "rename",
      label: t("common.rename"),
      icon: <Pencil size={14} />,
      disabled: !canEdit,
      onClick: () => onBeginEdit(),
    },
    {
      key: "delete",
      label: t("common.delete"),
      icon: <Trash2 size={14} />,
      danger: true,
      disabled: !canEdit,
      onClick: () => onDelete(),
    },
  ];

  return (
    <header className={chatStyles.chatTitleBar}>
      <div className={chatStyles.chatTitleLeft}>
        <div className={chatStyles.chatTitleCluster}>
          {editing ? (
            <input
              className={chatStyles.chatTitleInput}
              autoFocus
              value={draft}
              onChange={(event) => onDraftChange(event.target.value)}
              onBlur={onCommitEdit}
              onKeyDown={(event) => {
                if (isImeComposing(event)) return;
                if (event.key === "Enter") onCommitEdit();
                if (event.key === "Escape") onCancelEdit();
              }}
            />
          ) : (
            <div className={chatStyles.chatTitleHeading}>
              <h1
                className={chatStyles.chatTitleText}
                title={title || t("onemind.chat.newChat")}
                onClick={() => {
                  if (canEdit) onBeginEdit();
                }}
              >
                {title || t("onemind.chat.newChat")}
              </h1>
              {pinned ? (
                <Pin
                  size={13}
                  strokeWidth={2}
                  className={chatStyles.chatTitlePinMark}
                  aria-hidden
                />
              ) : null}
            </div>
          )}
          <div
            className={cx(
              chatStyles.chatTitleActions,
              (editing || moreOpen) && chatStyles.chatTitleActionsOpen,
            )}
          >
            <button
              type="button"
              className={chatStyles.chatTitleEditBtn}
              onClick={onBeginEdit}
              disabled={!canEdit || editing}
              aria-label={t("common.edit")}
              title={t("common.edit")}
            >
              <Pencil size={14} strokeWidth={2} aria-hidden />
            </button>
            <Dropdown
              menu={{ items: menuItems }}
              trigger={["click"]}
              placement="bottomRight"
              open={moreOpen}
              onOpenChange={setMoreOpen}
            >
              <button
                type="button"
                className={chatStyles.chatTitleEditBtn}
                aria-label={t("common.more", "更多")}
                title={t("common.more", "更多")}
              >
                <MoreVertical size={14} strokeWidth={2} aria-hidden />
              </button>
            </Dropdown>
          </div>
        </div>
      </div>
      {sideSlot}
    </header>
  );
}
