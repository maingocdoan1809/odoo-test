import { useState } from "react";
import type { Models } from "../../../shared/api/types";
import { AiUsageBar } from "./AiUsageBar";

// A ring that fills with the context window (or, when the CLI gives none, the fullest plan limit);
// click or hover opens the usage popover.
export function ContextRing({
  usage,
  limits,
  size = 22,
}: {
  usage?: Models["UsagePayload"];
  limits?: Models["LimitsPayload"];
  size?: number;
}) {
  const [open, setOpen] = useState(false);
  const used = usage?.availability === "available" ? usage.contextUsed : null;
  const total = usage?.availability === "available" ? usage.contextWindow : null;
  const windows = limits?.availability === "available" ? (limits.windows ?? []) : [];
  const ratio =
    used != null && total
      ? Math.min(1, used / total)
      : windows.length
        ? Math.min(1, Math.max(...windows.map((w) => w.usedPercent)) / 100)
        : null;
  const pct = ratio == null ? null : Math.round(ratio * 100);
  const r = (size - 4) / 2;
  const c = 2 * Math.PI * r;
  const tone = (ratio ?? 0) >= 0.9 ? "var(--red, #cf222e)" : (ratio ?? 0) >= 0.7 ? "var(--amber, #9a6700)" : "var(--accent, #0969da)";
  return (
    <span className={"context-ring" + (open ? " is-open" : "")} onBlur={() => setOpen(false)}>
      <button
        type="button"
        className="context-ring-btn"
        aria-label={pct == null ? "Hạn mức và ngữ cảnh: chưa có dữ liệu" : `Hạn mức và ngữ cảnh: ${pct}%`}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
          <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--line-strong)" strokeWidth="3" strokeDasharray={ratio == null ? "2 3" : undefined} />
          {ratio != null && (
            <circle
              cx={size / 2}
              cy={size / 2}
              r={r}
              fill="none"
              stroke={tone}
              strokeWidth="3"
              strokeLinecap="round"
              strokeDasharray={`${c * ratio} ${c}`}
              transform={`rotate(-90 ${size / 2} ${size / 2})`}
            />
          )}
        </svg>
      </button>
      <div className="usage-popover" role="dialog" aria-label="Hạn mức sử dụng">
        <AiUsageBar usage={usage} limits={limits} />
      </div>
    </span>
  );
}
