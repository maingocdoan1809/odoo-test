import { useEffect, useRef, useState } from "react";
import { Check, Loader2 } from "lucide-react";
import type { SessionSnapshot } from "../../../shared/session/snapshot";
import type { SessionEvent } from "../../../shared/api/types";

export const STEPS = [
  { key: "upload", label: "Tải file" },
  { key: "env", label: "Kiểm tra môi trường" },
  { key: "analyze", label: "Phân tích" },
  { key: "review", label: "Duyệt" },
  { key: "run", label: "Chạy" },
  { key: "result", label: "Kết quả" },
] as const;
export type StepKey = (typeof STEPS)[number]["key"];

// Backend phase -> stepper position. DRAFT without a workbook is still "upload".
export function stepOf(s: Pick<SessionSnapshot, "phase" | "workbook" | "cases">, envOk?: boolean): StepKey {
  switch (s.phase) {
    case "DRAFT":
      return !s.workbook ? "upload" : envOk ? "analyze" : "env";
    case "ANALYZING":
      return "analyze";
    case "REVIEW":
      return "review";
    case "PREPARING":
    case "RUNNING":
      return "run";
    case "TRIAGE":
    case "STOPPED":
    case "DONE":
      return "result";
    default:
      return "upload";
  }
}

export function PhaseStepper({ s, envOk }: { s: SessionSnapshot; envOk?: boolean }) {
  const current = STEPS.findIndex((x) => x.key === stepOf(s, envOk));
  return (
    <ol className="phase-stepper" aria-label="Tiến trình phiên">
      {STEPS.map((step, i) => {
        const state = i < current ? "done" : i === current ? "current" : "todo";
        return (
          <li key={step.key} data-state={state} aria-current={state === "current" ? "step" : undefined}>
            <span className="phase-dot">{state === "done" ? <Check size={12} aria-hidden="true" /> : i + 1}</span>
            <span className="phase-label">{step.label}</span>
          </li>
        );
      })}
    </ol>
  );
}

function when(ms: number) {
  return new Date(ms).toLocaleString("vi-VN", { hour12: false });
}

// One quiet line under the title: what was uploaded, not a card.
export function WorkbookMeta({ s }: { s: SessionSnapshot }) {
  const w = s.workbook;
  if (!w) return null;
  const parts = [
    s.cases?.length ? `${s.cases.length} testcase` : null,
    `bản ${w.revision}`,
    `tải lúc ${when(w.createdAt)}`,
  ].filter(Boolean);
  return <span className="workbook-meta">{parts.join(" · ")}</span>;
}

const TASKS = ["Đọc workbook", "Nhận diện testcase", "AI rà soát và đề xuất"];

function elapsed(ms: number) {
  const sec = Math.max(0, Math.floor(ms / 1000));
  return sec < 60 ? `${sec}s` : `${Math.floor(sec / 60)}p ${String(sec % 60).padStart(2, "0")}s`;
}

type Activity = { id: number; kind: string; payload: Record<string, unknown> };

function latestNote(events: SessionEvent[]): string {
  for (const raw of [...events].reverse()) {
    const e = raw as unknown as Activity;
    if (e.kind === "agent.plan.updated") {
      const steps = (e.payload.steps as { text: string; status: string }[]) ?? [];
      const running = steps.find((x) => x.status === "running") ?? steps.find((x) => x.status === "pending");
      if (running) return running.text;
    }
    if (e.kind === "agent.tool.completed" || e.kind === "agent.tool.started") {
      const p = e.payload as { name?: string; summary?: string };
      return p.summary || p.name || "";
    }
  }
  return "";
}

export function AnalysisProgress({
  s,
  activity,
  onStop,
}: {
  s: SessionSnapshot;
  activity: SessionEvent[];
  onStop: () => void;
}) {
  const start = useRef(Date.now());
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const planned = (() => {
    for (const raw of [...activity].reverse()) {
      const e = raw as unknown as Activity;
      if (e.kind === "agent.plan.updated") return (e.payload.steps as { text: string; status: string }[]) ?? [];
    }
    return [];
  })();
  const note = latestNote(activity);
  const doneCount = planned.filter((p) => p.status === "completed").length;
  return (
    <section className="analysis-progress" role="status" aria-live="polite">
      <div className="analysis-progress-head">
        <Loader2 size={18} className="spin" aria-hidden="true" />
        <strong>Đang phân tích Excel…</strong>
        <small>{elapsed(now - start.current)}</small>
        <button type="button" onClick={onStop}>
          Dừng
        </button>
      </div>
      <ul className="analysis-tasks">
        {(planned.length ? planned : TASKS.map((text, i) => ({ text, status: i === 0 ? "running" : "pending" }))).map((t) => (
          <li key={t.text} data-state={t.status}>
            <span className="task-mark">{t.status === "completed" ? <Check size={12} aria-hidden="true" /> : null}</span>
            {t.text}
          </li>
        ))}
      </ul>
      {planned.length > 0 && (
        <small>
          {doneCount}/{planned.length} bước xong
        </small>
      )}
      {note && <p className="analysis-note">{note}</p>}
      {!note && !planned.length && <p className="analysis-note">Đang chờ AI phản hồi. Bước này có thể mất vài phút với workbook lớn.</p>}
    </section>
  );
}

type QCase = { caseId: string; selected?: boolean; analysis?: { verdict?: string; questions?: { question: string }[] } | null };

// Questions often differ only by case id or cell address ("... ca D0036_01-30 ... K43"),
// so compare them with those tokens masked and show the template once.
const SHEET_REF = /D\d{4}_\d+_[^!?]{1,60}![A-Z]{1,3}\d+/g;
const CASE_REF = /D\d{4}_\d+-\d+/g;
export function maskQuestion(q: string) {
  return q.replace(SHEET_REF, "‹ô›").replace(CASE_REF, "‹case›").replace(/\s+/g, " ").trim();
}

export function groupQuestions(cases: QCase[]) {
  const groups = new Map<string, { questions: string[]; caseIds: string[]; raw: string[] }>();
  for (const c of cases) {
    if (c.selected === false || c.analysis?.verdict !== "needs_info") continue;
    const raw = [...new Set((c.analysis.questions ?? []).map((q) => q.question.trim()).filter(Boolean))];
    if (!raw.length) continue;
    const masked = [...new Set(raw.map(maskQuestion))];
    const key = masked.join("\u0001");
    const group = groups.get(key) ?? { questions: masked, caseIds: [], raw };
    group.caseIds.push(c.caseId);
    groups.set(key, group);
  }
  // A group of one case keeps the original wording; a merged group shows the template.
  return [...groups.values()]
    .map((g) => ({ questions: g.caseIds.length === 1 ? g.raw : g.questions, caseIds: g.caseIds }))
    .sort((a, b) => b.caseIds.length - a.caseIds.length);
}

export function ReviewQuestions({ s }: { s: SessionSnapshot }) {
  const groups = groupQuestions((s.cases ?? []) as unknown as QCase[]);
  if (!groups.length) return null;
  const total = groups.reduce((n, g) => n + g.caseIds.length, 0);
  return (
    <details className="accordion review-questions" aria-label="Câu hỏi cần làm rõ" open={groups.length <= 3}>
      <summary className="review-questions-head">
        <strong>Cần làm rõ</strong>
        <small>
          {total} case · {groups.length} nhóm câu hỏi
        </small>
      </summary>
      <div className="review-questions-list">
      {groups.map((g, i) => (
        <details key={g.questions.join("|")} open={i === 0 && g.caseIds.length > 1}>
          <summary>
            <span className="q-title">{g.questions[0]}</span>
            <span className="q-count">{g.caseIds.length} case</span>
          </summary>
          {g.questions.length > 1 && (
            <ol>
              {g.questions.map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ol>
          )}
          <div className="q-cases">
            {g.caseIds.slice(0, 12).map((id) => (
              <code key={id}>{id}</code>
            ))}
            {g.caseIds.length > 12 && <small>+{g.caseIds.length - 12} case khác</small>}
          </div>
        </details>
      ))}
      </div>
    </details>
  );
}

const SEGMENTS = [
  ["PASS", "pass"],
  ["FAIL", "fail"],
  ["BLOCKED", "blocked"],
] as const;

export function RunSummary({ s }: { s: SessionSnapshot }) {
  const cases = (s.cases ?? []).filter((c) => c.selected !== false);
  if (!cases.length) return null;
  const count = (v: string) => cases.filter((c) => (c.verdict || "").toUpperCase() === v).length;
  const finished = SEGMENTS.reduce((n, [v]) => n + count(v), 0);
  const waiting = cases.length - finished;
  const pct = (n: number) => `${(n / cases.length) * 100}%`;
  return (
    <section className="run-summary" aria-label="Tổng kết chạy">
      <div className="run-bar" role="img" aria-label={`${finished}/${cases.length} case đã có kết quả`}>
        {SEGMENTS.map(([v, tone]) => (
          <span key={v} className={"run-seg is-" + tone} style={{ width: pct(count(v)) }} />
        ))}
      </div>
      <div className="run-stats">
        {SEGMENTS.map(([v, tone]) => (
          <span key={v} className={"run-stat is-" + tone}>
            <b>{count(v)}</b> {v}
          </span>
        ))}
        <span className="run-stat">
          <b>{waiting}</b> chờ chạy
        </span>
        <small>
          {finished}/{cases.length} case
        </small>
      </div>
    </section>
  );
}
