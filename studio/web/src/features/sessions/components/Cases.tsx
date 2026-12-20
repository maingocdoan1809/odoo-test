import { useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { ConfirmButton } from "../../../shared/components/ConfirmButton";
import { CaseRow } from "./CaseRow";
import type { Models, SessionEvent } from "../../../shared/api/types";
import { Tabs, VerdictBadge } from "../../../shared/components";
import { useSessionQuery } from "../../../app/routes";
import type { Action } from "../hooks/useSession";
type Case = Models["CaseView"];
import { CaseStepList } from "./CaseStepList";
import { fields } from "./caseFields";
import { CaseEditor } from "./CaseEditor";
import { TriageModal } from "./TriageModal";
import { text } from "../../../shared/api/snapshot";
import { HybridPanel } from "./HybridPanel";

function isTypingTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    target.isContentEditable
  );
}

const VERDICT_ORDER = ["PASS", "FAIL", "BLOCKED"];

export function Cases({
  session,
  events,
  act,
  error,
}: {
  session: Models["SessionDetail"];
  events: SessionEvent[];
  act: Action;
  error: string;
}) {
  const { caseId, filter, update } = useSessionQuery();
  const [editor, edit] = useState<{ item?: Case; revision: number }>(),
    [triage, set] = useState<Case>();
  const [status, change] = useState("");
  const [zoomed, setZoomed] = useState(false);

  const allCases = session.cases ?? [];
  const verdictCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const c of allCases) {
      const key = c.verdict || c.status;
      if (key) counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    const keys = [
      ...VERDICT_ORDER.filter((k) => counts.has(k)),
      ...[...counts.keys()].filter((k) => !VERDICT_ORDER.includes(k)),
    ];
    return keys.map((k) => ({ key: k, count: counts.get(k) ?? 0 }));
  }, [allCases]);

  const list = useMemo(
    () =>
      allCases.filter(
        (c) =>
          (!status || c.status === status || c.verdict === status) &&
          (c.caseId + " " + c.title)
            .toLowerCase()
            .includes(filter.toLowerCase()),
      ),
    [allCases, status, filter],
  );

  const activeIdx = Math.max(
    0,
    list.findIndex((c) => c.caseId === caseId),
  );
  const item = list[activeIdx] ?? list[0];
  const editable = ["DRAFT", "REVIEW"].includes(session.phase);

  const hasResult = Boolean(
    item?.result ||
      events.some(
        (e) =>
          (e.kind === "oqa.step.started" || e.kind === "oqa.step.finished") &&
          e.payload.caseId === item?.caseId,
      ),
  );

  const [detailTab, setDetailTab] = useState<string>(
    hasResult ? "Kết quả & Ảnh" : "Kịch bản & Phân tích",
  );

  useEffect(() => {
    if (!hasResult && detailTab === "Kết quả & Ảnh") {
      setDetailTab("Kịch bản & Phân tích");
    }
  }, [hasResult, detailTab]);

  const goCase = (delta: number) => {
    if (!list.length) return;
    const nextIdx = Math.min(list.length - 1, Math.max(0, activeIdx + delta));
    if (nextIdx !== activeIdx && list[nextIdx]) {
      update("case", list[nextIdx].caseId);
    }
  };

  useEffect(() => {
    if (!list.length) return;
    function onKeyDown(e: KeyboardEvent) {
      if (
        e.altKey ||
        e.ctrlKey ||
        e.metaKey ||
        isTypingTarget(e.target) ||
        editor ||
        triage
      ) {
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        goCase(-1);
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        goCase(1);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [list, activeIdx, editor, triage]);

  const resultError =
    item?.result && typeof item.result === "object" && "error" in item.result
      ? text((item.result as Record<string, unknown>).error)
      : "";

  return (
    <div className="review">
      <aside className="panel case-sidebar" aria-label="Danh sách testcase">
        <div className="case-sidebar-head">
          <div className="case-sidebar-title">
            <b>Testcase</b>
            <span className="case-count-pill">
              {list.length}
              {status || filter ? ` / ${allCases.length}` : ""}
            </span>
          </div>
          {editable && (
            <button
              type="button"
              className="btn-compact"
              onClick={() => edit({ revision: session.revision })}
            >
              + Thêm
            </button>
          )}
        </div>

        <div className="case-filters">
          <input
            type="search"
            placeholder="Tìm mã hoặc tên case…"
            value={filter}
            onChange={(e) => update("filter", e.target.value)}
          />
          {verdictCounts.length > 0 && (
            <div className="verdict-filter-pills" role="group" aria-label="Lọc trạng thái testcase">
              <button
                type="button"
                className={"filter-pill" + (status === "" ? " is-active" : "")}
                aria-pressed={status === ""}
                onClick={() => change("")}
              >
                Tất cả <span>{allCases.length}</span>
              </button>
              {verdictCounts.map(({ key, count }) => (
                <button
                  key={key}
                  type="button"
                  className={
                    "filter-pill is-" +
                    key.toLowerCase() +
                    (status === key ? " is-active" : "")
                  }
                  aria-pressed={status === key}
                  onClick={() => change(status === key ? "" : key)}
                >
                  {key} <span>{count}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="case-list-scroll">
          {list.length ? (
            list.map((c) => (
              <CaseRow
                key={c.caseId}
                item={c}
                active={item === c}
                choose={(id) => update("case", id)}
                editable={editable}
                act={act}
                revision={session.revision}
              />
            ))
          ) : (
            <p className="case-list-empty">Không có testcase khớp bộ lọc.</p>
          )}
        </div>
      </aside>

      <section className="panel case-detail">
        {item ? (
          <>
            <header className="case-detail-head">
              <div className="case-detail-heading">
                <div className="case-detail-meta">
                  <span className="case-id-chip">{item.caseId}</span>
                  <VerdictBadge
                    value={item.verdict || item.status || "Chờ chạy"}
                  />
                  {item.source?.sheet && (
                    <small className="case-source-ref">
                      {item.source.sheet} {item.source.range}
                    </small>
                  )}
                </div>
                <h2>{item.title}</h2>
              </div>

              <div className="case-detail-actions">
                {list.length > 1 && (
                  <div className="case-nav-group" role="group" aria-label="Chuyển testcase">
                    <span className="case-nav-counter">
                      {activeIdx + 1} / {list.length}
                    </span>
                    <button
                      type="button"
                      className="ev-icon-btn"
                      aria-label="Case trước"
                      title="Case trước (↑)"
                      disabled={activeIdx <= 0}
                      onClick={() => goCase(-1)}
                    >
                      <ChevronUp size={16} />
                    </button>
                    <button
                      type="button"
                      className="ev-icon-btn"
                      aria-label="Case tiếp"
                      title="Case tiếp (↓)"
                      disabled={activeIdx >= list.length - 1}
                      onClick={() => goCase(1)}
                    >
                      <ChevronDown size={16} />
                    </button>
                  </div>
                )}

                {editable && (
                  <>
                    <button
                      type="button"
                      onClick={() => edit({ item, revision: session.revision })}
                    >
                      Sửa
                    </button>
                    <ConfirmButton
                      message={"Xóa " + item.caseId + "?"}
                      onConfirm={() =>
                        act(
                          "/cases/" +
                            item.caseId +
                            "?baseRevision=" +
                            session.revision,
                          undefined,
                          "DELETE",
                        )
                      }
                    >
                      Xóa
                    </ConfirmButton>
                  </>
                )}
                {item.verdict === "FAIL" && (
                  <button type="button" onClick={() => set(item)}>
                    Phân loại lỗi
                  </button>
                )}
                {item.verdict === "PASS" &&
                  ["APPROVE", "REJECT"].map((action) => (
                    <ConfirmButton
                      key={action}
                      withReason
                      message={
                        (action === "APPROVE" ? "Duyệt " : "Bác ") +
                        item.caseId +
                        "?"
                      }
                      onConfirm={(reason) =>
                        act("/cases/" + item.caseId + "/review-pass", {
                          action,
                          reason,
                        })
                      }
                    >
                      {action === "APPROVE" ? "Duyệt PASS" : "Bác PASS"}
                    </ConfirmButton>
                  ))}
              </div>
            </header>

            {resultError && (
              <div className="case-error-banner" role="alert">
                {resultError}
              </div>
            )}

            {hasResult && (
              <div className="case-detail-tabs">
                <Tabs
                  items={["Kết quả & Ảnh", "Kịch bản & Phân tích", ...(
                    item.runner === "hybrid" && !editable ? ["Lệnh Hybrid"] : []
                  )]}
                  value={detailTab}
                  onSelect={setDetailTab}
                />
              </div>
            )}

            {hasResult && detailTab === "Lệnh Hybrid" && item.runner === "hybrid" && !editable ? (
              <HybridPanel key={item.caseId} session={session} item={item} events={events} act={act} />
            ) : hasResult && detailTab === "Kết quả & Ảnh" ? (
              <CaseStepList
                cursor={session.eventCursor}
                key={item.caseId}
                item={item}
                events={events}
                zoomed={zoomed}
                onZoomChange={setZoomed}
              />
            ) : (
              <div className="case-spec-body">
                {(editable || !hasResult) &&
                  <HybridPanel key={item.caseId} session={session} item={item} events={events} act={act} />}
                <div className="case-spec-grid">
                  {(Object.keys(fields) as (keyof typeof fields)[]).map(
                    (k) =>
                      k !== "title" &&
                      item[k] && (
                        <div key={k} className="case-spec-card">
                          <small>{fields[k]}</small>
                          <p>{item[k]}</p>
                        </div>
                      ),
                  )}
                </div>
                {item.analysis?.steps.map((step) => (
                  <article key={step.n} className="analysis-step">
                    <b>
                      {step.n}. {step.action}
                    </b>
                    <p>{step.expected}</p>
                    <small>
                      {step.oracle.ref} · {step.oracle.quote}
                    </small>
                  </article>
                ))}
                {item.analysis && (
                  <details>
                    <summary>Chi tiết phân tích</summary>
                    <pre>{JSON.stringify(item.analysis, null, 2)}</pre>
                  </details>
                )}
              </div>
            )}
          </>
        ) : (
          <p className="case-list-empty">Chưa có testcase phù hợp.</p>
        )}
      </section>

      {editor && (
        <CaseEditor
          sessionId={session.id}
          {...editor}
          act={act}
          error={error}
          close={() => edit(undefined)}
        />
      )}
      {triage && (
        <TriageModal
          item={triage}
          act={act}
          error={error}
          close={() => set(undefined)}
        />
      )}
    </div>
  );
}
