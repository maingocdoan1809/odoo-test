import { useResource } from "../../../shared/api/useResource";
import type { Models } from "../../../shared/api/types";
import { useState } from "react";
export function VerdictSummary({
  counts,
}: {
  counts: Models["SessionDetail"]["counts"];
}) {
  if (!counts) return null;
  const keys = new Set(["PASS", "FAIL", "BLOCKED", ...Object.keys(counts)]);
  return (
    <small>
      {Array.from(keys, (v) => v + " " + (counts[v] ?? 0)).join(" · ")}
    </small>
  );
}
function Counts({ id }: { id: string }) {
  const { data, error } = useResource<Models["SessionDetail"]>(
    "/sessions/" + encodeURIComponent(id),
  );
  if (!data) return <small>{error || "Đang tải…"}</small>;
  return <VerdictSummary counts={data.counts} />;
}
export function VerdictCounts({ id }: { id: string }) {
  const [open, set] = useState(false);
  return (
    <details onToggle={(e) => set(e.currentTarget.open)}>
      <summary>Kết quả</summary>
      {open && <Counts id={id} />}
    </details>
  );
}
