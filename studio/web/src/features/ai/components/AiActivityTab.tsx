import { FilterGroup } from "../../../shared/components/FilterGroup";
import { groupActivity } from "../hooks/activity";
import { useState } from "react";
import type { SessionEvent } from "../../../shared/api/types";
export function AiActivityTab({ events }: { events: SessionEvent[] }) {
  const [caseId, pick] = useState(""),
    [turn, setTurn] = useState("");
  return (
    <div className="feed">
      <FilterGroup count={Number(Boolean(caseId)) + Number(Boolean(turn))} reset={() => { pick(""); setTurn(""); }}>
        <input
          placeholder="Lọc theo case"
          value={caseId}
          onChange={(e) => pick(e.target.value)}
        />
        <input
          placeholder="Lọc theo lượt"
          value={turn}
          onChange={(e) => setTurn(e.target.value)}
        />
      </FilterGroup>
      {groupActivity(events)
        .filter(
          (e) =>
            (!caseId || e.caseId?.includes(caseId)) &&
            (!turn || e.turnId?.includes(turn)),
        )
        .map((e) => {
          switch (e.kind) {
            case "agent.summary.delta":
              return (
                <details key={e.id}>
                  <summary>Suy nghĩ / Tóm tắt AI</summary>
                  <article>{e.payload.text}</article>
                </details>
              );
            case "agent.plan.updated":
              return (
                <ol key={e.id}>
                  {e.payload.steps.map((s, i) => (
                    <li key={i}>
                      {s.text} · {s.status}
                    </li>
                  ))}
                </ol>
              );
            case "agent.tool.started":
            case "agent.tool.completed":
              return (
                <details key={e.id}>
                  <summary>
                    {e.payload.name} · {e.payload.status}
                  </summary>
                  {e.payload.summary}
                </details>
              );
            case "oqa.phase.changed":
              return (
                <p key={e.id}>
                  {e.payload.phase} {e.payload.reason}
                </p>
              );
            default:
              return null;
          }
        })}
    </div>
  );
}
