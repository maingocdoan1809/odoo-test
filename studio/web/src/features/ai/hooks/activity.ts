import type { SessionEvent } from "../../../shared/api/types";
export function groupActivity(events: SessionEvent[]) {
  const rows = new Map<string, SessionEvent>();
  for (const event of events) {
    switch (event.kind) {
      case "agent.summary.delta": {
        const key = JSON.stringify([
          "summary",
          event.turnId,
          event.payload.itemId,
        ]);
        const first = rows.get(key);
        rows.set(
          key,
          first?.kind === "agent.summary.delta"
            ? {
                ...first,
                payload: {
                  ...first.payload,
                  text: first.payload.text + event.payload.text,
                },
              }
            : event,
        );
        break;
      }
      case "agent.tool.started":
      case "agent.tool.completed": {
        const key = JSON.stringify([
          "tool",
          event.turnId,
          event.payload.toolCallId,
        ]);
        const first = rows.get(key);
        if (
          first?.kind === "agent.tool.completed" &&
          event.kind === "agent.tool.started"
        )
          break;
        rows.set(key, {
          ...event,
          id: first?.id ?? event.id,
          caseId: event.caseId ?? first?.caseId,
        });
        break;
      }
      case "agent.plan.updated":
      case "oqa.phase.changed":
        rows.set(String(event.id), event);
    }
  }
  return [...rows.values()];
}
