import { ProposalDiffCard, proposalsFor } from "./ProposalDiffCard";
import { useState } from "react";
import type { Models, SessionEvent } from "../../../shared/api/types";
import type { Action } from "../../sessions/hooks/useSession";
type Props = {
  session: Models["SessionDetail"];
  events: SessionEvent[];
  act: Action;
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
export function AiChatTab({ session, events, act }: Props) {
  const [text, set] = useState("");
  const streamed = collectMessages(events);
  return (
    <>
      <div className="feed">
        {session.chat?.map((m) => (
          <article key={m.id}>
            <small>{m.role === "user" ? "Bạn" : m.role}</small>
            {m.content}
          </article>
        ))}
        {Array.from(streamed).map(
          ([id, content]) =>
            !session.chat?.some((m) => m.id === id) && (
              <article key={id}>{content}</article>
            ),
        )}
      </div>
      {proposalsFor(session, events).map((p) => (
        <ProposalDiffCard key={p.id} proposal={p} session={session} act={act} />
      ))}
      <textarea
        aria-label="Tin nhắn AI"
        rows={4}
        placeholder="Yêu cầu AI điều chỉnh testcase…"
        value={text}
        onChange={(e) => set(e.target.value)}
      />
      <div className="row">
        <button
          className="primary"
          disabled={!text.trim()}
          onClick={async () => {
            if (
              await act("/chat", {
                message: text,
                baseRevision: session.revision,
              })
            )
              set("");
          }}
        >
          Gửi
        </button>
        <button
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
      </div>
    </>
  );
}
