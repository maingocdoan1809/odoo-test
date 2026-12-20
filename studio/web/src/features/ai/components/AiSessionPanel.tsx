import { PermissionRequests } from "./PermissionRequests";
import {
  snapshotUsage,
  type SessionSnapshot,
} from "../../../shared/api/snapshot";
import { useAiActivity, type createActivity } from "../hooks/useAiActivity";
import { AiUsageBar } from "./AiUsageBar";
import { useState } from "react";
import { Tabs } from "../../../shared/components";
import type { SessionEvent } from "../../../shared/api/types";
import type { Action } from "../../sessions/hooks/useSession";
type Props = {
  session: SessionSnapshot;
  events: SessionEvent[];
  act: Action;
};
import { AiChatTab } from "./AiChatTab";
import { AiActivityTab } from "./AiActivityTab";
export function AiSessionPanel(props: Props) {
  const { events, session, act } = props;
  const [tab, set] = useState("Chat");
  const last = [...events].reverse();
  const stored = snapshotUsage(session.usage);
  const usage = last.find(
    (e) =>
      e.kind === "agent.usage.updated" &&
      (!stored || e.id > session.eventCursor),
  );
  const limits = last.find((e) => e.kind === "agent.limits.updated")?.payload;
  const turn = last.find((e) => e.turnId)?.turnId;
  const activeUsage =
    usage?.kind === "agent.usage.updated" ? usage.payload : stored;
  const provider =
    activeUsage && typeof activeUsage.provider === "string"
      ? activeUsage.provider
      : "";
  const heading =
    session.aiModel || (provider ? `Trợ lý AI · ${provider}` : "Trợ lý AI");
  return (
    <section className="panel stack ai-session-panel">
      <div className="ai-panel-head">
        <b>{heading}</b>
        {provider && session.aiModel && (
          <span className="ai-provider-chip">{provider}</span>
        )}
      </div>
      <AiUsageBar usage={activeUsage} limits={limits} />
      <PermissionRequests {...props} />
      <Tabs items={["Chat", "Hoạt động"]} value={tab} onSelect={set} />
      <div hidden={tab !== "Chat"}>
        <AiChatTab {...props} />
      </div>
      {tab === "Hoạt động" && <AiActivityTab events={events} />}
      {turn && (
        <button
          onClick={() => act("/turns/" + encodeURIComponent(turn) + "/cancel")}
        >
          Dừng lượt AI
        </button>
      )}
    </section>
  );
}

export function LiveAiPanel({
  activity,
  ...props
}: Omit<Props, "events"> & { activity: ReturnType<typeof createActivity> }) {
  const events = useAiActivity(activity);
  return <AiSessionPanel {...props} events={events} />;
}
