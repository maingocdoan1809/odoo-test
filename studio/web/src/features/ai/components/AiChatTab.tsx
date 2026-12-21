import { ProposalDiffCard, proposalsFor } from "./ProposalDiffCard";
import { useEffect, useRef, useState } from "react";
import { Pause } from "lucide-react";
import { ContextRing } from "./ContextRing";
import type { Models, SessionEvent, SessionAction } from "../../../shared/api/types";
type Props = {
  session: Models["SessionDetail"];
  events: SessionEvent[];
  act: SessionAction;
  usage?: Models["UsagePayload"];
  limits?: Models["LimitsPayload"];
};
export function collectMessages(events: SessionEvent[]) {
  const messages = new Map<string, string>();
  for (const e of events) {
    if (e.kind === "agent.message.delta")
      messages.set(
        e.payload.messageId,
        (messages.get(e.payload.messageId) ?? "") + e.payload.text,
      );
    if (e.kind === "agent.message.final")
      messages.set(e.payload.messageId, e.payload.text);
  }
  return messages;
}
export function AiChatTab({ session, events, act, usage, limits }: Props) {
  const [text, set] = useState("");
  const streamed = collectMessages(events);
  const end = useRef<HTMLDivElement>(null);
  const count = (session.chat?.length ?? 0) + streamed.size;
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [count, events.length]);
  const turn = [...events].reverse().find((e) => e.turnId)?.turnId;
  const stop = () => act(turn ? "/turns/" + encodeURIComponent(turn) + "/cancel" : "/stop");
  const send = async () => {
    if (!text.trim()) return;
    if (await act("/chat", { message: text, baseRevision: session.revision })) set("");
  };
  return (
    <div className="chat-tab">
      <div className="feed chat-scroll">
        {session.chat?.map((m) => (
          <article key={m.id} className={"bubble " + (m.role === "user" ? "is-user" : "is-ai")}>
            {m.content}
          </article>
        ))}
        {Array.from(streamed).map(
          ([id, content]) =>
            !session.chat?.some((m) => m.id === id) && (
              <article key={id} className="bubble is-ai">{content}</article>
            ),
        )}
        {proposalsFor(session, events).map((p) => (
          <ProposalDiffCard key={p.id} proposal={p} session={session} act={act} />
        ))}
        <div ref={end} />
      </div>
      <div className="composer">
        <textarea
          aria-label="Tin nhắn AI"
          rows={2}
          placeholder="Nhắn cho AI… (Enter để gửi, Shift+Enter xuống dòng)"
          value={text}
          onChange={(e) => set(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send();
            }
          }}
        />
        <div className="composer-actions">
          <button
            type="button"
            className="link-btn"
            disabled={!session.workbook}
            onClick={() =>
              act("/reread", {
                baseRevision: session.revision,
                instructions: text || undefined,
                workbookRevisionId: session.workbook?.id,
              })
            }
          >
            Đọc lại Excel
          </button>
          <ContextRing usage={usage} limits={limits} />
          {session.aiBusy ? (
            <button type="button" className="icon-btn is-stop" aria-label="Dừng lượt AI" title="Dừng lượt AI" onClick={() => void stop()}>
              <Pause size={16} />
            </button>
          ) : (
            <button className="primary" disabled={!text.trim()} onClick={() => void send()}>
              Gửi
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
