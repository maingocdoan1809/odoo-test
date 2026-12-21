import { useState, useSyncExternalStore } from "react";
import type { Models, SessionAction } from "../../../shared/api/types";

type Case = Models["CaseView"];

export const ANALYSIS_LABEL: Record<string, string> = {
  needs_info: "Cần làm rõ",
  ready: "Sẵn sàng",
  skip: "Bỏ qua",
};
const SOURCE_LABEL: Record<string, string> = { testcase: "Testcase", bd: "BD", gap: "Thiếu dữ liệu" };

// What the list shows as the case's state: a run result wins, then the analysis verdict, then the raw status.
export function caseState(c: Case): { key: string; label: string } {
  if (c.verdict) return { key: c.verdict, label: c.verdict };
  const v = c.analysis?.verdict;
  if (v) return { key: v, label: ANALYSIS_LABEL[v] ?? v };
  return { key: c.status ?? "", label: c.status ?? "" };
}

// Answers are drafted across many cases and sent to the AI in one message.
const drafts = new Map<string, string>();
const listeners = new Set<() => void>();
let version = 0;
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => void listeners.delete(fn);
};
const snapshot = () => version;
function setDraft(key: string, value: string) {
  if (value) drafts.set(key, value);
  else drafts.delete(key);
  version += 1;
  listeners.forEach((fn) => fn());
}
const draftKey = (sessionId: string, caseId: string, i: number) => `${sessionId}:${caseId}:${i}`;

type Session = Models["SessionDetail"];

export function collectAnswers(session: Session) {
  const out: { caseId: string; items: { question: string; answer: string }[] }[] = [];
  for (const c of session.cases ?? []) {
    if (c.analysis?.verdict !== "needs_info") continue;
    const items = (c.analysis.questions ?? [])
      .map((q, i) => ({ question: q.question, answer: (drafts.get(draftKey(session.id, c.caseId, i)) ?? "").trim() }))
      .filter((x) => x.answer);
    if (items.length) out.push({ caseId: c.caseId, items });
  }
  return out;
}

export function answerMessage(answers: ReturnType<typeof collectAnswers>) {
  return (
    "Trả lời các câu hỏi cần làm rõ:\n\n" +
    answers
      .map((a) => `## ${a.caseId}\n` + a.items.map((x, n) => `${n + 1}. ${x.question}\n→ ${x.answer}`).join("\n"))
      .join("\n\n") +
    "\n\nHãy cập nhật phân tích của các case trên theo câu trả lời."
  );
}

// One bar for the whole session: shows how many cases have drafted answers and sends them together.
export function AnswerBar({ session, act }: { session: Session; act: SessionAction }) {
  useSyncExternalStore(subscribe, snapshot);
  const [sent, setSent] = useState(false);
  const answers = collectAnswers(session);
  const total = answers.reduce((n, a) => n + a.items.length, 0);
  if (!answers.length && !sent) return null;
  return (
    <div className="answer-bar" role="status">
      <span>
        {answers.length
          ? `Đã soạn ${total} câu trả lời cho ${answers.length} case`
          : "Đã gửi. AI đang cập nhật phân tích, mở Trợ lý AI để theo dõi."}
      </span>
      {answers.length > 0 && (
        <>
          <button
            type="button"
            onClick={() => {
              answers.forEach((a) => (session.cases?.find((c) => c.caseId === a.caseId)?.analysis?.questions ?? []).forEach((_, i) => setDraft(draftKey(session.id, a.caseId, i), "")));
              setSent(false);
            }}
          >
            Xóa nháp
          </button>
          <button
            type="button"
            className="primary"
            onClick={async () => {
              if (await act("/chat", { message: answerMessage(answers), baseRevision: session.revision })) {
                answers.forEach((a) => (session.cases?.find((c) => c.caseId === a.caseId)?.analysis?.questions ?? []).forEach((_, i) => setDraft(draftKey(session.id, a.caseId, i), "")));
                setSent(true);
              }
            }}
          >
            Gửi tất cả cho AI
          </button>
        </>
      )}
    </div>
  );
}

export function CaseQuestions({ item, sessionId, editable }: { item: Case; sessionId: string; editable: boolean }) {
  useSyncExternalStore(subscribe, snapshot);
  const questions = item.analysis?.verdict === "needs_info" ? (item.analysis.questions ?? []) : [];
  if (!questions.length) return null;
  return (
    <section className="case-questions" aria-label="Cần xác nhận">
      <header>
        <strong>Cần xác nhận</strong>
        <small>{questions.length} câu hỏi cho case này</small>
      </header>
      <ol>
        {questions.map((q, i) => (
          <li key={i}>
            <p>{q.question}</p>
            {(q.quote || q.ref) && (
              <small>
                {SOURCE_LABEL[q.source] ?? q.source}
                {q.ref ? ` · ${q.ref}` : ""}
                {q.quote ? ` · “${q.quote}”` : ""}
              </small>
            )}
            {editable && (
              <textarea
                aria-label={`Trả lời câu ${i + 1}`}
                rows={2}
                placeholder="Nhập câu trả lời, nháp tự lưu khi chuyển case…"
                value={drafts.get(draftKey(sessionId, item.caseId, i)) ?? ""}
                onChange={(e) => setDraft(draftKey(sessionId, item.caseId, i), e.target.value)}
              />
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
