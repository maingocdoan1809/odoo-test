import { ConfirmButton } from "../../../shared/components/ConfirmButton";
import { CodeDiffViewer } from "../../../shared/components";
import {
  record,
  type Proposal,
  type SessionSnapshot,
  type Change,
} from "../../../shared/api/snapshot";
import type { SessionEvent } from "../../../shared/api/types";
import type { Action } from "../../sessions/hooks/useSession";

function validChange(c: Change) {
  return (
    typeof c.caseId === "string" &&
    ((c.op === "update" && record(c.before) && record(c.after)) ||
      (c.op === "insert" && c.before === null && record(c.after)) ||
      (c.op === "delete" && record(c.before) && c.after === null))
  );
}
export function ProposalDiffCard({
  proposal,
  session,
  act,
}: {
  proposal: Proposal;
  session: SessionSnapshot;
  act: Action;
}) {
  const stale =
    proposal.status === "stale" || proposal.baseRevision !== session.revision;
  const rows = proposal.changes ?? [];
  const ready =
    proposal.status === "ready" && rows.length > 0 && rows.every(validChange);
  return (
    <article>
      <strong>{proposal.summary}</strong>
      <small>
        Đề xuất {proposal.id} · v{proposal.baseRevision}
      </small>
      {rows.map((change, i) => (
        <details open key={i}>
          <summary>
            {change.op === "delete"
              ? "Xóa"
              : change.op === "insert"
                ? "Thêm"
                : "Sửa"}{" "}
            · {String(change.caseId)}
          </summary>
          <CodeDiffViewer
            before={JSON.stringify(change.before ?? null, null, 2)}
            after={JSON.stringify(change.after ?? null, null, 2)}
          />
        </details>
      ))}
      {stale ? (
        <p>Đề xuất đã cũ. Hãy yêu cầu AI cập nhật.</p>
      ) : ready ? (
        <ConfirmButton
          message="Áp dụng đề xuất vào bản nháp để kiểm tra trước khi duyệt?"
          onConfirm={() =>
            act("/proposals/" + encodeURIComponent(proposal.id) + "/apply", {
              baseRevision: proposal.baseRevision,
            })
          }
        >
          Áp dụng đề xuất
        </ConfirmButton>
      ) : (
        <small>Chưa có đủ dữ liệu để áp dụng.</small>
      )}
    </article>
  );
}
export function proposalsFor(session: SessionSnapshot, events: SessionEvent[]) {
  const stale = new Set<string>();
  for (const event of events)
    if (
      event.kind === "session.proposal.stale" &&
      event.id > session.eventCursor
    )
      stale.add(event.payload.proposalId);
  // Ready events carry only an ID. useSession refreshes the snapshot with the actual diff.
  return (session.proposals ?? [])
    .filter((p) => p.status === "ready" || p.status === "stale")
    .map((p) => (stale.has(p.id) ? { ...p, status: "stale" as const } : p));
}
