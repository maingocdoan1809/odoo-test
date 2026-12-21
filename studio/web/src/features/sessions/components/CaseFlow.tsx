import { Check } from "lucide-react";
import type { Models } from "../../../shared/api/types";

type Case = Models["CaseView"];

// Excel cells hold "1. step\n2. step" or "- point"; show the content, not the numbering.
export function lines(text?: string | null): string[] {
  return (text ?? "")
    .split(/\r?\n/)
    .map((l) => l.replace(/^\s*(?:\d+[.)]|[-+•*])\s*/, "").trim())
    .filter(Boolean);
}

export function CaseFlow({ item }: { item: Case }) {
  const pre = lines(item.precondition);
  const meta = [item.role && `Vai trò: ${item.role}`, ...lines(item.data).map((d) => `Dữ liệu: ${d}`)].filter(Boolean) as string[];
  const analysed = item.analysis?.steps ?? [];
  // One analysed step may hold several numbered lines; split them, keeping the check on the last line.
  const steps = analysed.length
    ? analysed.flatMap((s) => {
        const parts = lines(s.action);
        const source = [s.oracle?.ref, s.oracle?.quote].filter(Boolean).join(" · ");
        return parts.map((text, i) => ({ text, expected: i === parts.length - 1 ? s.expected : "", source: i === parts.length - 1 ? source : "" }));
      })
    : lines(item.steps).map((text) => ({ text, expected: "", source: "" }));
  const expected = lines(item.expected);
  return (
    <div className="case-flow">
      {(pre.length > 0 || meta.length > 0) && (
        <section className="flow-pre" aria-label="Điều kiện">
          <h3>Điều kiện</h3>
          <div className="flow-chips">
            {pre.map((t) => (
              <span key={t} className="flow-chip">
                <Check size={12} aria-hidden="true" /> {t}
              </span>
            ))}
            {meta.map((t) => (
              <span key={t} className="flow-chip is-meta">
                {t}
              </span>
            ))}
          </div>
        </section>
      )}
      {steps.length > 0 && (
        <section aria-label="Các bước">
          <h3>Các bước</h3>
          <ol className="flow-steps">
            {steps.map((s, i) => (
              <li key={i}>
                <span className="flow-num">{i + 1}</span>
                <div>
                  <p>{s.text}</p>
                  {s.expected && (
                    <p className="flow-step-expected">
                      <Check size={12} aria-hidden="true" /> {s.expected}
                    </p>
                  )}
                  {s.source && <small>{s.source}</small>}
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}
      {expected.length > 0 && (
        <section className="flow-expected" aria-label="Kết quả mong đợi">
          <h3>Kết quả mong đợi</h3>
          <ul>
            {expected.map((t) => (
              <li key={t}>
                <Check size={14} aria-hidden="true" />
                <span>{t}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
