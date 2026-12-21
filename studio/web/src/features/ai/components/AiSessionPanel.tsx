import { PermissionRequests } from "./PermissionRequests";
import {
  snapshotUsage,
  type SessionSnapshot,
} from "../../../shared/session/snapshot";
import { useAiActivity, type createActivity } from "../hooks/useAiActivity";
import { useState } from "react";
import { Tabs } from "../../../shared/components";
import type { SessionEvent, SessionAction } from "../../../shared/api/types";
type Props = {
  session: SessionSnapshot;
  events: SessionEvent[];
  act: SessionAction;
};
import { AiChatTab } from "./AiChatTab";
import { AiActivityTab } from "./AiActivityTab";
export function AiSessionPanel(props: Props) {
  const { events, session } = props;
  const [tab, set] = useState("Chat");
  const last = [...events].reverse();
  const stored = snapshotUsage(session.usage);
  const usage = last.find(
    (e) =>
      e.kind === "agent.usage.updated" &&
      (!stored || e.id > session.eventCursor),
  );
  const limits = last.find((e) => e.kind === "agent.limits.updated")?.payload;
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
      <small className="ai-model">
        {heading}
        {provider && session.aiModel ? ` · ${provider}` : ""}
      </small>
      <PermissionRequests {...props} />
      <Tabs items={["Chat", "Hoạt động"]} value={tab} onSelect={set} />
      <div className="ai-body" hidden={tab !== "Chat" && false}>
        <div className="ai-body-chat" hidden={tab !== "Chat"}>
          <AiChatTab {...props} usage={activeUsage} limits={limits} />
        </div>
        {tab === "Hoạt động" && <AiActivityTab events={events} />}
      </div>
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
