import { VerdictSummary } from "../components/VerdictCounts";
import { text, type SessionSnapshot } from "../../../shared/session/snapshot";
import { ConfirmButton } from "../../../shared/components/ConfirmButton";
import { Modal, Badge } from "../../../shared/components";
import { LiveAiPanel } from "../../ai/components/AiSessionPanel";
import { useLocation, useParams } from "react-router-dom";
import { useId, useState } from "react";
import { PanelRightClose, PanelRightOpen, Download } from "lucide-react";
import { PhaseBadge } from "../../../shared/components";
import { uploadWorkbook, reportUrl } from "../../../shared/api/httpClient";
import type { SessionEvent, SessionAction } from "../../../shared/api/types";
import { useSession } from "../hooks/useSession";
import { WorkbookUploader } from "./SessionCreatePage";
import { Cases } from "../components/Cases";

type Props = {
  s: SessionSnapshot;
  act: SessionAction;
  events: SessionEvent[];
};
export function canApprove(s: SessionSnapshot) {
  const selected = s.cases?.filter((c) => c.selected !== false) ?? [];
  return Boolean(
    s.phase === "REVIEW" &&
    (!s.blockedReason || selected.some((c) => c.runner === "hybrid")) &&
    !s.blockers?.length &&
    !(Array.isArray(s.envGate?.unresolved) && s.envGate.unresolved.length) &&
    s.snapshotHash &&
    s.oqaStrategyHash &&
    selected.length &&
    !selected.some((c) => c.runner === "hybrid" && !c.hybridRecipe),
  );
}
export function ApprovalGateBar({ s, act, events }: Props) {
  const [waive, show] = useState(false);
  const [failed, fail] = useState(false);
  const waiveFormId = useId();
  const latest = [...events].reverse();
  const gate = latest.find((e) => e.kind === "session.gate.updated");
  return (
    <>
      {s.blockers?.map((b, i) => (
        <p key={i} role="alert">
          {text(b.message ?? b.label ?? b.id ?? b)} {text(b.status)}
        </p>
      ))}
      {s.envGate != null && (
        <details>
          <summary>Môi trường</summary>
          <pre>{text(s.envGate)}</pre>
        </details>
      )}
      {s.cases
        ?.filter(
          (c) => c.selected !== false && c.analysis?.verdict === "needs_info",
        )
        .map((c) => (
          <article key={c.caseId}>
            {c.caseId} · Cần làm rõ{" "}
            {c.analysis?.questions?.map((q) => q.question).join(" · ")}
          </article>
        ))}
      {gate && (
        <details>
          <summary>Điều kiện chạy</summary>
          <pre>{JSON.stringify(gate.payload.conditions, null, 2)}</pre>
        </details>
      )}
      {(s.blockedReason ||
        gate ||
        s.envGate != null ||
        !!s.blockers?.length) && (
        <div className="row">
          <strong>{s.blockedReason}</strong>
          <button onClick={() => act("/env-check/sync-lang")}>
            Đồng bộ ngôn ngữ
          </button>
          <button onClick={() => act("/env-check/accept-lang")}>
            Chấp nhận ngôn ngữ
          </button>
          <button onClick={() => show(true)}>Miễn điều kiện</button>
          {waive && (
            <Modal
              size="sm"
              title="Miễn điều kiện môi trường"
              onClose={() => show(false)}
              footer={
                <>
                  <button type="button" onClick={() => show(false)}>
                    Hủy
                  </button>
                  <button
                    type="submit"
                    form={waiveFormId}
                    className="primary"
                  >
                    Xác nhận miễn
                  </button>
                </>
              }
            >
              <form
                id={waiveFormId}
                className="stack"
                onSubmit={async (e) => {
                  e.preventDefault();
                  const f = new FormData(e.currentTarget);
                  if (await act("/env-gate/waive", Object.fromEntries(f)))
                    show(false);
                  else fail(true);
                }}
              >
                <label>
                  Điều kiện
                  <input required name="requirement" />
                </label>
                <label>
                  Lý do
                  <textarea name="reason" required />
                </label>
                {failed && <p role="alert">Không thể miễn điều kiện này.</p>}
              </form>
            </Modal>
          )}
        </div>
      )}
      <ConfirmButton
        key={s.revision}
        className="primary"
        disabled={!canApprove(s)}
        message={
          "Duyệt phiên bản " + s.revision + " và chạy các testcase đã chọn?"
        }
        onConfirm={() =>
          act("/approve", {
            baseRevision: s.revision,
            snapshotHash: s.snapshotHash,
            oqaStrategyHash: s.oqaStrategyHash,
          })
        }
      >
        Duyệt và chạy
      </ConfirmButton>
    </>
  );
}
export function RunToolbar({
  s,
  act,
  events,
  showAi,
  onToggleAi,
}: Props & { showAi?: boolean; onToggleAi?: () => void }) {
  const [stopping, set] = useState(false);
  return (
    <div className="session-toolbar">
      <div className="session-toolbar-left">
        <VerdictSummary counts={s.counts} />
        {["pending_triage", "pending_reviews"].map((k) => {
          const pending =
            k === "pending_triage" ? s.pendingTriage : s.pendingReviews;
          const count =
            pending?.length ??
            s.cases?.filter((c) => c.status?.toLowerCase() === k).length;
          return count ? (
            <Badge key={k}>
              {k === "pending_triage" ? "Chờ phân loại" : "Chờ duyệt"} · {count}
            </Badge>
          ) : null;
        })}
      </div>
      <div className="session-toolbar-actions">
        {["DRAFT", "REVIEW"].includes(s.phase) && s.workbook && (
          <button onClick={() => act("/analyze", { baseRevision: s.revision })}>
            Phân tích Excel
          </button>
        )}
        {s.phase === "REVIEW" && (
          <ApprovalGateBar s={s} act={act} events={events} />
        )}
        {["RUNNING", "ANALYZING", "PREPARING"].includes(s.phase) && (
          <button
            onClick={async () => {
              set(true);
              try {
                await act("/stop");
              } finally {
                set(false);
              }
            }}
          >
            {stopping ? "Đang dừng…" : "Dừng phiên"}
          </button>
        )}
        {s.phase === "STOPPED" && (
          <button onClick={() => act("/resume")}>Tiếp tục</button>
        )}
        {["DONE", "STOPPED", "TRIAGE"].includes(s.phase) && (
          <>
            <button onClick={() => act("/rerun", { failedOnly: true })}>
              Chạy lại case lỗi
            </button>
            <button onClick={() => act("/rerun", { failedOnly: false })}>
              Chạy lại tất cả
            </button>
            <a className="btn-link" href={reportUrl(s.id)}>
              <Download size={14} />
              Tải báo cáo Excel
            </a>
          </>
        )}
        {onToggleAi && (
          <button
            type="button"
            className={"ai-toggle-btn" + (showAi ? " is-open" : "")}
            aria-pressed={Boolean(showAi)}
            onClick={onToggleAi}
            title={showAi ? "Ẩn bảng Trợ lý AI" : "Mở bảng Trợ lý AI & Hoạt động"}
          >
            {showAi ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
            <span>Trợ lý AI</span>
          </button>
        )}
      </div>
    </div>
  );
}
function Detail({ id }: { id: string }) {
  const [pane, setPane] = useState("cases");
  const [aiOverride, setAiOverride] = useState<boolean | null>(null);
  const {
    data: s,
    activity,
    events,
    busy,
    error,
    act,
    reload,
    run,
  } = useSession(id);
  const [warning, set] = useState(useLocation().state?.warning);
  if (!s) return <p>{error || "Đang tải phiên…"}</p>;
  const defaultAiOpen = !["DONE", "TRIAGE"].includes(s.phase);
  const showAi = aiOverride ?? defaultAiOpen;
  return (
    <div className="session-page">
      <div className="session-header">
        <div className="session-header-title">
          <h1>{s.workbook?.filename || id}</h1>
          <PhaseBadge value={s.phase} />
          <small className="session-meta">
            {s.workspaceRef} · {s.odooProfile} · v{s.revision}
          </small>
        </div>
      </div>
      {(error || warning) && (
        <p role="alert">
          {error || warning}
          <button onClick={() => location.reload()}>Tải lại phiên</button>
        </p>
      )}
      <fieldset disabled={busy}>
        <RunToolbar
          s={s}
          events={events}
          act={act}
          showAi={showAi}
          onToggleAi={() => setAiOverride(!showAi)}
        />
        {["DRAFT", "REVIEW"].includes(s.phase) && (
          <details open={!s.workbook}>
            <summary>Tải Excel lên</summary>
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                const file = new FormData(e.currentTarget).get("file") as File;
                void run(async () => {
                  await uploadWorkbook(id, file, s.revision);
                  set("");
                  await reload();
                });
              }}
            >
              <WorkbookUploader />
              <button>Tải lên</button>
            </form>
          </details>
        )}
        <div className="phone-switch" role="group" aria-label="Nội dung phiên">
          <button type="button" aria-pressed={pane === "cases"} onClick={() => setPane("cases")}>Testcase</button>
          <button type="button" aria-pressed={pane === "ai"} onClick={() => setPane("ai")}>Trợ lý AI</button>
        </div>
        <div
          className={"studio" + (showAi ? "" : " is-ai-hidden")}
          data-pane={pane}
        >
          <Cases session={s} events={events} act={act} error={error} />
          {showAi && <LiveAiPanel activity={activity} session={s} act={act} />}
        </div>
      </fieldset>
    </div>
  );
}
export function SessionDetailPage() {
  const id = useParams().id!;
  return <Detail key={id} id={id} />;
}
