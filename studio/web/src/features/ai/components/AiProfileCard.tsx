import { useEffect, useState } from "react";
import {
  Activity,
  Cpu,
  LogIn,
  LogOut,
  MoreHorizontal,
  Pencil,
  Power,
  Trash2,
  X,
} from "lucide-react";
import {
  ActionList,
  ActionMenu,
  IconButton,
  ProgressBar,
} from "@primer/react";
import type { Models } from "../../../shared/api/types";
import { request } from "../../../shared/api/httpClient";
import { mutate, useAction } from "../../../shared/api/useResource";
import {
  Button,
  ConfirmDialog,
  StatusBadge,
} from "../../../shared/components";

type Profile = Models["AiProfile"];

const USAGE_POLL_MS = 30_000;

function formatTime(ts?: number) {
  if (!ts) return "";
  const ms = ts < 1e12 ? ts * 1000 : ts;
  return new Date(ms).toLocaleTimeString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function barColor(pct: number) {
  if (pct >= 85) return "danger.emphasis";
  if (pct >= 65) return "attention.emphasis";
  return "accent.emphasis";
}

export function AiProfileCard({
  p,
  reload,
  notify,
  edit,
  login,
}: {
  p: Profile;
  reload: () => Promise<Profile[] | undefined>;
  notify: (message: string) => void;
  edit: () => void;
  login: (id: string) => void;
}) {
  const path = "/ai-profiles/" + p.id;
  const { run, busy, error } = useAction();
  const [probe, setProbe] = useState(p.probe);
  const [models, setModels] = useState<Models["AiModel"][]>();
  const [limits, setLimits] = useState<Models["Limits"]>();
  const [limitsLoading, setLimitsLoading] = useState(false);
  const [confirmKind, setConfirmKind] = useState<"logout" | "delete" | null>(
    null,
  );

  useEffect(() => {
    setProbe(p.probe);
  }, [p.probe]);

  const isDisabled = p.enabled === false;
  const isLoggedIn = probe?.status === "logged_in";
  const shared = Boolean(p.sameAccount?.length || p.sameCredential?.length);

  // Realtime usage polling for enabled, logged-in profiles (no manual button needed)
  useEffect(() => {
    if (isDisabled || !isLoggedIn) {
      setLimits(undefined);
      setLimitsLoading(false);
      return;
    }
    let cancelled = false;
    const fetchLimits = async (initial: boolean) => {
      if (initial) setLimitsLoading(true);
      try {
        const next = await request<Models["Limits"]>(path + "/limits");
        if (!cancelled) setLimits(next);
      } catch {
        // Keep last known usage snapshot if a background poll fails transiently.
      } finally {
        if (!cancelled && initial) setLimitsLoading(false);
      }
    };
    void fetchLimits(true);
    const timer = window.setInterval(() => {
      void fetchLimits(false);
    }, USAGE_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [path, isDisabled, isLoggedIn]);

  const handleLogin = () =>
    run(async () => {
      const attempt = await mutate<Models["LoginAttempt"]>(path + "/login");
      if (attempt) login(attempt.id);
    });

  const handleLogout = () =>
    run(async () => {
      await mutate(path + "/logout");
      setProbe(undefined);
      setLimits(undefined);
      await reload();
    });

  const handleDelete = () =>
    run(async () => {
      notify("");
      const ack = await mutate<Models["Acknowledged"]>(
        path,
        undefined,
        "DELETE",
      );
      if (!ack?.ok) throw Error("Máy chủ chưa xác nhận xóa profile.");
      const profiles = await reload();
      const retained = profiles?.find((profile) => profile.id === p.id);
      if (!profiles || retained?.enabled)
        notify(
          "Chưa xác minh được trạng thái " +
            p.name +
            ". Hãy tải lại danh sách.",
        );
      else
        notify(
          retained
            ? "Đã vô hiệu hóa " + p.name + " để giữ lịch sử phiên."
            : "Đã xóa profile " + p.name + ".",
        );
    });

  const metaBits = [
    probe?.version || null,
    probe?.skillVersion ? `OQA v${probe.skillVersion}` : null,
    probe?.account || probe?.detail || null,
  ].filter(Boolean);

  return (
    <fieldset
      className={"panel ai-card" + (isDisabled ? " is-disabled" : "")}
      disabled={busy}
    >
      <div className="ai-card-head">
        <div className="ai-card-id">
          <span className="ai-provider-chip">{p.provider}</span>
          <b className="ai-card-name">{p.name}</b>
          <StatusBadge
            value={isDisabled ? "disabled" : probe?.status || "Chưa kiểm tra"}
          />
        </div>

        <div className="ai-card-controls">
          {!isDisabled && !isLoggedIn && (
            <Button
              variant="primary"
              size="small"
              onClick={handleLogin}
            >
              Đăng nhập
            </Button>
          )}
          <ActionMenu>
            <ActionMenu.Anchor>
              <IconButton
                icon={MoreHorizontal}
                variant="invisible"
                size="small"
                aria-label={`Thao tác cho ${p.name}`}
              />
            </ActionMenu.Anchor>
            <ActionMenu.Overlay align="end">
              <ActionList>
                <ActionList.Item
                  onSelect={() =>
                    run(async () => {
                      const next = await mutate<Models["AiProbe"]>(
                        path + "/probe",
                      );
                      setProbe(next);
                      await reload();
                    })
                  }
                >
                  <ActionList.LeadingVisual>
                    <Activity size={15} />
                  </ActionList.LeadingVisual>
                  Kiểm tra CLI
                </ActionList.Item>
                <ActionList.Item
                  onSelect={() =>
                    run(async () => {
                      setModels(
                        await request<Models["AiModel"][]>(path + "/models"),
                      );
                    })
                  }
                >
                  <ActionList.LeadingVisual>
                    <Cpu size={15} />
                  </ActionList.LeadingVisual>
                  Xem model khả dụng
                </ActionList.Item>
                <ActionList.Item onSelect={edit}>
                  <ActionList.LeadingVisual>
                    <Pencil size={15} />
                  </ActionList.LeadingVisual>
                  Sửa cấu hình
                </ActionList.Item>

                <ActionList.Divider />

                {!isLoggedIn ? (
                  <ActionList.Item onSelect={handleLogin}>
                    <ActionList.LeadingVisual>
                      <LogIn size={15} />
                    </ActionList.LeadingVisual>
                    Đăng nhập
                  </ActionList.Item>
                ) : (
                  <ActionList.Item onSelect={() => setConfirmKind("logout")}>
                    <ActionList.LeadingVisual>
                      <LogOut size={15} />
                    </ActionList.LeadingVisual>
                    Đăng xuất
                  </ActionList.Item>
                )}

                <ActionList.Item
                  onSelect={() =>
                    run(async () => {
                      await mutate(path, { enabled: isDisabled }, "PATCH");
                      await reload();
                    })
                  }
                >
                  <ActionList.LeadingVisual>
                    <Power size={15} />
                  </ActionList.LeadingVisual>
                  {isDisabled ? "Kích hoạt" : "Vô hiệu hóa"}
                </ActionList.Item>

                <ActionList.Divider />

                <ActionList.Item
                  variant="danger"
                  onSelect={() => setConfirmKind("delete")}
                >
                  <ActionList.LeadingVisual>
                    <Trash2 size={15} />
                  </ActionList.LeadingVisual>
                  Xóa profile
                </ActionList.Item>
              </ActionList>
            </ActionMenu.Overlay>
          </ActionMenu>
        </div>
      </div>

      {shared && (
        <div className="ai-warn-banner">
          Profile này dùng chung tài khoản hoặc thông tin đăng nhập.
        </div>
      )}

      <div className="ai-meta-line">
        {metaBits.length > 0 && (
          <span className="ai-meta-summary" title={metaBits.join(" · ")}>
            {metaBits.join(" · ")}
          </span>
        )}
        <code className="ai-meta-path" title={p.executable || "Tự động dò theo PATH"}>
          {p.executable || "CLI tự động dò theo PATH"}
        </code>
      </div>

      {/* Realtime usage block */}
      {!isDisabled && isLoggedIn && (
        <div className="ai-usage-live">
          <div className="ai-usage-head">
            <span className="ai-meta-label">Hạn mức trực tiếp</span>
            {limits?.timestamp && (
              <span className="ai-usage-time">
                Cập nhật {formatTime(limits.timestamp)}
              </span>
            )}
          </div>
          {limitsLoading && !limits ? (
            <span className="ai-usage-empty">Đang đọc hạn mức từ CLI…</span>
          ) : limits?.availability === "available" &&
            limits.windows &&
            limits.windows.length > 0 ? (
            <div className="ai-usage-bars">
              {limits.windows.map((w) => {
                const pct = Math.min(100, Math.max(0, w.usedPercent ?? 0));
                return (
                  <div key={w.label} className="ai-limit-row">
                    <div className="ai-limit-head">
                      <span>{w.label}</span>
                      <strong>{pct}%</strong>
                    </div>
                    <ProgressBar
                      aria-label={w.label}
                      progress={pct}
                      bg={barColor(pct)}
                    />
                  </div>
                );
              })}
            </div>
          ) : (
            <span className="ai-usage-empty">
              CLI hiện chưa cung cấp dữ liệu hạn mức
            </span>
          )}
        </div>
      )}

      {models && (
        <div className="ai-detail-strip">
          <div className="ai-detail-head">
            <span className="ai-meta-label">
              Model khả dụng ({models.length})
            </span>
            <IconButton
              icon={X}
              variant="invisible"
              size="small"
              aria-label="Ẩn danh sách model"
              onClick={() => setModels(undefined)}
            />
          </div>
          {models.map((m) => (
            <div key={m.id} className="ai-model-chip">
              <strong>{m.label}</strong>
              <small>{m.efforts?.join(", ") || "mặc định"}</small>
            </div>
          ))}
        </div>
      )}

      {error && <p role="alert">{error}</p>}

      {confirmKind === "logout" && (
        <ConfirmDialog
          title="Xác nhận đăng xuất"
          onClose={() => setConfirmKind(null)}
          onConfirm={() => {
            setConfirmKind(null);
            void handleLogout();
          }}
        >
          <p>
            {shared
              ? "Đăng xuất có thể ảnh hưởng các profile dùng chung. Tiếp tục?"
              : "Đăng xuất CLI?"}
          </p>
        </ConfirmDialog>
      )}

      {confirmKind === "delete" && (
        <ConfirmDialog
          title="Xác nhận xóa profile"
          onClose={() => setConfirmKind(null)}
          onConfirm={() => {
            setConfirmKind(null);
            void handleDelete();
          }}
        >
          <p>
            {`Xóa profile ${p.name}? Nếu đã có phiên liên kết, profile sẽ bị vô hiệu hóa.`}
          </p>
        </ConfirmDialog>
      )}
    </fieldset>
  );
}
