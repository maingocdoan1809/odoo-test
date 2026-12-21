import type { Models } from "../../../shared/api/types";

function resetText(t?: number | null) {
  if (!t) return "";
  const date = new Date(t < 1e12 ? t * 1000 : t);
  const soon = date.getTime() - Date.now() < 24 * 3600 * 1000;
  return (
    "Đặt lại " +
    (soon
      ? date.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" })
      : date.toLocaleString("vi-VN", { weekday: "short", hour: "2-digit", minute: "2-digit" }))
  );
}

// Popover body: plan limits first (as in the CLI), then the context window and token counts.
export function AiUsageBar({
  usage,
  limits,
}: {
  usage?: Models["UsagePayload"];
  limits?: Models["LimitsPayload"];
}) {
  const hasContext = usage?.availability === "available" && usage.contextWindow && usage.contextUsed != null;
  return (
    <div className="usage-pop">
      <div className="usage-pop-title">
        Hạn mức sử dụng{limits?.provider ? ` · ${limits.provider}` : ""}
      </div>
      {limits?.availability === "available" && limits.windows?.length ? (
        limits.windows.map((w) => (
          <div className="usage-row" key={w.label}>
            <div className="usage-row-head">
              <span>{w.label}</span>
              <span>
                {resetText(w.resetAt)} <b>{Math.round(w.usedPercent)}%</b>
              </span>
            </div>
            <progress aria-label={w.label} max={100} value={w.usedPercent} />
          </div>
        ))
      ) : (
        <p className="usage-empty">CLI chưa cung cấp hạn mức</p>
      )}
      <div className="usage-pop-title">Ngữ cảnh</div>
      {hasContext ? (
        <div className="usage-row">
          <div className="usage-row-head">
            <span>
              {usage.contextUsed!.toLocaleString("vi-VN")} / {usage.contextWindow!.toLocaleString("vi-VN")} token
            </span>
            <b>{Math.round((usage.contextUsed! / usage.contextWindow!) * 100)}%</b>
          </div>
          <progress aria-label="Ngữ cảnh" max={usage.contextWindow!} value={usage.contextUsed!} />
        </div>
      ) : (
        <p className="usage-empty">CLI chưa cung cấp ngữ cảnh</p>
      )}
      {usage?.availability === "available" && (
        <p className="usage-empty">
          Lượt {usage.turnTokens ?? "—"} · Phiên {usage.sessionTokens ?? "—"} token
        </p>
      )}
    </div>
  );
}
