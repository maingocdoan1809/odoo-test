import type { SessionSnapshot } from "../../../shared/api/snapshot";
import type { SessionEvent } from "../../../shared/api/types";
import type { Action } from "../../sessions/hooks/useSession";
export function PermissionRequests({
  session,
  events,
  act,
}: {
  session: SessionSnapshot;
  events: SessionEvent[];
  act: Action;
}) {
  const pending = new Map<string, { requestId: string; name: string }>();
  for (const p of session.pendingPermissions ?? []) {
    if (typeof p.requestId === "string" && typeof p.name === "string")
      pending.set(p.requestId, { requestId: p.requestId, name: p.name });
  }
  for (const e of events) {
    if (session.pendingPermissions && e.id <= session.eventCursor) continue;
    if (e.kind === "agent.permission.requested")
      pending.set(e.payload.requestId, e.payload);
    if (e.kind === "agent.permission.resolved")
      pending.delete(e.payload.requestId);
  }
  return (
    <>
      {[...pending.values()].map((p) => (
        <article key={p.requestId}>
          AI xin phép dùng {p.name}
          <div className="row">
            {["accept", "decline"].map((decision) => (
              <button
                key={decision}
                onClick={() =>
                  act("/permissions/" + encodeURIComponent(p.requestId), {
                    decision,
                  })
                }
              >
                {decision === "accept" ? "Cho phép" : "Từ chối"}
              </button>
            ))}
          </div>
        </article>
      ))}
    </>
  );
}
