import type { Models } from "../../../shared/api/types";
function stamp(t: number) {
  return new Date(t < 1e12 ? t * 1000 : t).toLocaleTimeString("vi-VN");
}
export function AiUsageBar({
  usage,
  limits,
}: {
  usage?: Models["UsagePayload"];
  limits?: Models["LimitsPayload"];
}) {
  return (
    <div>
      {usage?.availability === "available" ? (
        <>
          <small>
            {usage.provider} · {stamp(usage.timestamp)} ·{" "}
            {usage.provider === "claude" ? "khi kết thúc lượt" : "theo đợt"}
          </small>
          <small>
            Lượt {usage.turnTokens ?? "—"} · Phiên {usage.sessionTokens ?? "—"}
          </small>
          {usage.contextWindow && usage.contextUsed != null ? (
            <>
              <progress
                aria-label="Ngữ cảnh"
                max={usage.contextWindow}
                value={usage.contextUsed}
              />
              <small>
                Ngữ cảnh {usage.contextUsed} / {usage.contextWindow}
              </small>
            </>
          ) : (
            <small>CLI chưa cung cấp ngữ cảnh</small>
          )}
        </>
      ) : (
        <small>CLI chưa cung cấp token</small>
      )}
      {limits?.availability === "available" ? (
        <>
          <small>
            Hạn mức · {limits.provider} · {stamp(limits.timestamp)}
          </small>
          {limits.windows?.map((w) => (
            <small key={w.label}>
              {w.label} · {w.usedPercent}%{" "}
              <progress aria-label={w.label} max={100} value={w.usedPercent} />
            </small>
          ))}
        </>
      ) : (
        <small>CLI chưa cung cấp hạn mức</small>
      )}
    </div>
  );
}
