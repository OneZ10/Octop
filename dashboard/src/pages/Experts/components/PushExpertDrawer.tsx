// dashboard/src/pages/Experts/components/PushExpertDrawer.tsx
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Alert, Button, Drawer, Radio, Select, Spin, Switch, Tag } from "antd";
import { message } from "@/utils/antdMessage";

import { request } from "../../../api/request";
import {
  publishedExpertsApi,
  type ExpertPushAudience,
  type ExpertPushResult,
  type ExpertPushRow,
  type ExpertPushStatus,
  type PublishedExpert,
} from "../../../api/modules/publishedExperts";
import { userGroupsApi, type UserGroup } from "../../../api/modules/userGroups";
import { userRolesApi, type UserRole } from "../../../api/modules/userRoles";
import { apiErrorMessage } from "../../../utils/apiError";
import styles from "../index.module.less";

/** One dashboard user row, as returned by ``GET /users``. */
interface UserOption {
  id: number;
  username: string;
  display_name?: string | null;
  disabled?: boolean;
}

export interface PushExpertDrawerProps {
  open: boolean;
  expert: PublishedExpert | null;
  onClose: () => void;
  /** Called after a push that created or updated at least one copy. */
  onPushed: () => void;
}

const ALL_AUDIENCES: ExpertPushAudience[] = ["all", "role", "user", "group"];

const PUSH_STATUS_COLORS: Record<ExpertPushStatus, string> = {
  pending: "default",
  installed: "green",
  outdated: "gold",
  updating: "processing",
  failed: "red",
  disabled: "default",
  archived: "default",
  source_removed: "orange",
};

export default function PushExpertDrawer({
  open,
  expert,
  onClose,
  onPushed,
}: PushExpertDrawerProps) {
  const { t } = useTranslation();
  const [audience, setAudience] = useState<ExpertPushAudience>("all");
  const [userIds, setUserIds] = useState<number[]>([]);
  const [role, setRole] = useState<string | undefined>(undefined);
  const [groupId, setGroupId] = useState<string | undefined>(undefined);
  const [includeAlreadyPushed, setIncludeAlreadyPushed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [loadingOptions, setLoadingOptions] = useState(false);
  const [users, setUsers] = useState<UserOption[]>([]);
  const [roles, setRoles] = useState<UserRole[]>([]);
  const [groups, setGroups] = useState<UserGroup[]>([]);
  const [result, setResult] = useState<ExpertPushResult | null>(null);
  const [pushes, setPushes] = useState<ExpertPushRow[]>([]);
  const [pushesLoading, setPushesLoading] = useState(false);

  useEffect(() => {
    if (!open) return;
    setAudience("all");
    setUserIds([]);
    setRole(undefined);
    setGroupId(undefined);
    setIncludeAlreadyPushed(false);
    setResult(null);
  }, [open, expert?.id]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoadingOptions(true);
    void Promise.all([
      request<UserOption[]>("/users").catch(() => [] as UserOption[]),
      userRolesApi.list().catch(() => [] as UserRole[]),
      userGroupsApi.list().catch(() => [] as UserGroup[]),
    ])
      .then(([userRows, roleRows, groupRows]) => {
        if (cancelled) return;
        setUsers(userRows.filter((row) => !row.disabled));
        setRoles(roleRows);
        setGroups(groupRows.filter((row) => row.enabled));
      })
      .finally(() => {
        if (!cancelled) setLoadingOptions(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  const loadPushes = useCallback(async () => {
    if (!expert) return;
    setPushesLoading(true);
    try {
      setPushes(await publishedExpertsApi.listPushes(expert.id));
    } catch {
      setPushes([]);
    } finally {
      setPushesLoading(false);
    }
  }, [expert]);

  useEffect(() => {
    if (!open) return;
    void loadPushes();
  }, [open, loadPushes]);

  const handleToggleDisabled = useCallback(
    async (row: ExpertPushRow, disabled: boolean) => {
      try {
        await publishedExpertsApi.setPushDisabled(row.push_id, disabled);
        message.success(
          disabled
            ? t("experts.published.disableSuccess", {
                name: row.target_username,
              })
            : t("experts.published.enableSuccess", {
                name: row.target_username,
              }),
        );
        await loadPushes();
      } catch (error) {
        message.error(
          apiErrorMessage(error, t("experts.published.disableFailed")),
        );
      }
    },
    [loadPushes, t],
  );

  const targetMissing = useMemo(() => {
    if (audience === "user") return userIds.length === 0;
    if (audience === "role") return !role;
    if (audience === "group") return !groupId;
    return false;
  }, [audience, groupId, role, userIds.length]);

  /** Explain a batch that touched nobody, instead of a bare "nothing changed". */
  const describeEmptyResult = useCallback(
    (pushed: ExpertPushResult): string => {
      const { already_pushed: already, self, disabled } = pushed.excluded;
      if (already.length > 0) {
        return t("experts.published.pushAllAlreadyPushed", {
          names: already.map((row) => row.username).join(", "),
        });
      }
      if (self > 0) return t("experts.published.pushOnlySelf");
      if (disabled > 0) return t("experts.published.pushAllDisabled");
      return t("experts.published.pushNothingChanged");
    },
    [t],
  );

  /** Recipients the batch left out, rendered under the result summary. */
  const excludedLines = useMemo(() => {
    if (!result) return [] as string[];
    const lines: string[] = [];
    if (result.excluded.self > 0) {
      lines.push(t("experts.published.pushExcludedSelf"));
    }
    if (result.excluded.already_pushed.length > 0) {
      lines.push(
        t("experts.published.pushExcludedAlready", {
          names: result.excluded.already_pushed
            .map((row) => row.username)
            .join(", "),
        }),
      );
    }
    if (result.excluded.disabled > 0) {
      lines.push(
        t("experts.published.pushExcludedDisabled", {
          count: result.excluded.disabled,
        }),
      );
    }
    return lines;
  }, [result, t]);

  const handlePush = useCallback(async () => {
    if (!expert) return;
    setSubmitting(true);
    try {
      const pushed = await publishedExpertsApi.push(expert.id, {
        audience,
        user_ids: audience === "user" ? userIds : undefined,
        role: audience === "role" ? role : undefined,
        group_id: audience === "group" ? groupId : undefined,
        include_already_pushed: includeAlreadyPushed,
      });
      setResult(pushed);
      const changed = pushed.counts.created + pushed.counts.updated;
      // The list can change even when nothing was created (a failed install
      // still records a row), so always re-read it before reporting.
      await loadPushes();
      if (pushed.counts.failed > 0) {
        message.warning(
          t("experts.published.pushPartial", {
            created: pushed.counts.created,
            updated: pushed.counts.updated,
            failed: pushed.counts.failed,
          }),
        );
      } else if (changed > 0) {
        message.success(
          t("experts.published.pushSuccess", {
            created: pushed.counts.created,
            updated: pushed.counts.updated,
          }),
        );
      } else {
        message.info(describeEmptyResult(pushed));
      }
      if (changed > 0) onPushed();
    } catch (error) {
      message.error(apiErrorMessage(error, t("experts.published.pushFailed")));
    } finally {
      setSubmitting(false);
    }
  }, [
    audience,
    describeEmptyResult,
    expert,
    groupId,
    loadPushes,
    includeAlreadyPushed,
    onPushed,
    role,
    t,
    userIds,
  ]);

  return (
    <Drawer
      open={open}
      width={560}
      destroyOnHidden
      onClose={onClose}
      title={t("experts.published.pushDrawerTitle")}
      footer={
        <div style={{ textAlign: "right" }}>
          <Button onClick={onClose} style={{ marginInlineEnd: 8 }}>
            {t("common.close")}
          </Button>
          <Button
            type="primary"
            loading={submitting}
            disabled={targetMissing}
            onClick={() => void handlePush()}
          >
            {t("experts.published.push")}
          </Button>
        </div>
      }
    >
      <Spin spinning={loadingOptions}>
        <div className={styles.marketDrawerDesc}>
          {t("experts.published.pushHint")}
        </div>
        <div className={styles.marketSectionTitle}>
          {t("experts.published.pushAudience")}
        </div>
        <Radio.Group
          value={audience}
          onChange={(event) =>
            setAudience(event.target.value as ExpertPushAudience)
          }
          optionType="button"
          buttonStyle="solid"
        >
          {ALL_AUDIENCES.map((value) => (
            <Radio.Button key={value} value={value}>
              {t(`experts.published.pushAudience_${value}`)}
            </Radio.Button>
          ))}
        </Radio.Group>

        {audience === "user" && (
          <Select
            mode="multiple"
            style={{ width: "100%", marginTop: 12 }}
            placeholder={t("experts.published.pushPickUsers")}
            value={userIds}
            onChange={setUserIds}
            optionFilterProp="label"
            options={users.map((row) => ({
              value: row.id,
              label: row.display_name
                ? `${row.display_name} (${row.username})`
                : row.username,
            }))}
          />
        )}

        {audience === "role" && (
          <Select
            style={{ width: "100%", marginTop: 12 }}
            placeholder={t("experts.published.pushPickRole")}
            value={role}
            onChange={setRole}
            optionFilterProp="label"
            options={roles.map((row) => ({
              value: row.user_role_id,
              label: row.user_role_name,
            }))}
          />
        )}

        {audience === "group" && (
          <Select
            style={{ width: "100%", marginTop: 12 }}
            placeholder={t("experts.published.pushPickGroup")}
            value={groupId}
            onChange={setGroupId}
            optionFilterProp="label"
            options={groups.map((row) => ({
              value: row.user_group_id,
              label: row.name,
            }))}
          />
        )}

        <div style={{ marginTop: 16 }}>
          <Switch
            checked={includeAlreadyPushed}
            onChange={setIncludeAlreadyPushed}
            style={{ marginInlineEnd: 8 }}
          />
          <span>{t("experts.published.pushIncludeExisting")}</span>
        </div>

        <div className={styles.marketSectionTitle} style={{ marginTop: 24 }}>
          {t("experts.published.pushListTitle")}
        </div>
        <Spin spinning={pushesLoading}>
          {pushes.length === 0 ? (
            <div className={styles.marketDrawerDesc}>
              {t("experts.published.pushListEmpty")}
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {pushes.map((row) => {
                const status = row.status as ExpertPushStatus;
                const disabled = status === "disabled";
                return (
                  <div
                    key={row.push_id}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      justifyContent: "space-between",
                      flexWrap: "wrap",
                    }}
                  >
                    <span>{row.target_username}</span>
                    <Tag color={PUSH_STATUS_COLORS[status] ?? "default"}>
                      {t(`experts.published.pushStatus_${status}`)}
                    </Tag>
                    {status === "archived" ? null : (
                      <Switch
                        size="small"
                        checked={!disabled}
                        onChange={(checked) =>
                          void handleToggleDisabled(row, !checked)
                        }
                      />
                    )}
                    {row.error ? (
                      <div
                        className={styles.marketMeta}
                        style={{ width: "100%" }}
                      >
                        {t("experts.published.pushRowError", {
                          error: row.error,
                        })}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}
        </Spin>

        {result && (
          <Alert
            style={{ marginTop: 16 }}
            type={result.counts.failed > 0 ? "warning" : "info"}
            showIcon
            message={t("experts.published.pushResultTitle")}
            description={
              <div>
                <div>
                  {t("experts.published.pushResultDetail", {
                    created: result.counts.created,
                    updated: result.counts.updated,
                    skipped: result.counts.skipped,
                    failed: result.counts.failed,
                  })}
                </div>
                {result.outcomes.length > 0 && (
                  <ul style={{ margin: "8px 0 0", paddingInlineStart: 18 }}>
                    {result.outcomes.map((row) => (
                      <li key={`${row.user_id}-${row.action}`}>
                        {t(`experts.published.pushOutcome_${row.action}`, {
                          name: row.username,
                          detail: row.detail ? `（${row.detail}）` : "",
                        })}
                      </li>
                    ))}
                  </ul>
                )}
                {excludedLines.length > 0 && (
                  <ul style={{ margin: "8px 0 0", paddingInlineStart: 18 }}>
                    {excludedLines.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                )}
              </div>
            }
          />
        )}
      </Spin>
    </Drawer>
  );
}
