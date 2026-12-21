import { VerdictSummary } from "../components/VerdictCounts";
import { text, type SessionSnapshot } from "../../../shared/session/snapshot";
import { ConfirmButton } from "../../../shared/components/ConfirmButton";
import { Badge } from "../../../shared/components";
import { LiveAiPanel } from "../../ai/components/AiSessionPanel";
import { useLocation, useParams } from "react-router-dom";
import { useCallback, useState } from "react";
import { MessageCircle, X, Download } from "lucide-react";
import { PhaseBadge } from "../../../shared/components";
import { uploadWorkbook, reportUrl } from "../../../shared/api/httpClient";
import type { SessionEvent, SessionAction } from "../../../shared/api/types";
import { useSession } from "../hooks/useSession";
import { WorkbookUploader } from "./SessionCreatePage";
import { Cases } from "../components/Cases";
import { EnvCheck } from "../components/EnvCheck";
import { PhaseStepper, WorkbookMeta, AnalysisProgress, RunSummary } from "../components/PhaseFlow";
import { useAiActivity } from "../../ai/hooks/useAiActivity";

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
  const hasIssues = Boolean(s.blockedReason || s.blockers?.length);
  return (
    <div className="gate-bar">
      {hasIssues && (
        <div className="gate-issues">
          {s.blockers?.map((b, i) => (
            <p key={i} role="alert">
              {text(b.message ?? b.label ?? b.id ?? b)} {text(b.status)}
            </p>
          ))}
          {s.blockedReason && <strong>{s.blockedReason}</strong>}
        </div>
      )}
      <div className="gate-actions">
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
      </div>
    </div>
  );
}
export function RunToolbar({
  s,
  act,
  events,
  analyzeBlocked,
}: Props & { analyzeBlocked?: boolean }) {
  const [stopping, set] = useState(false);
  const [sending, setSending] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const missingRecipes =
    s.cases?.filter(
      (c) => c.selected !== false && c.runner === "hybrid" && c.analysis?.verdict === "ready" && !c.hybridRecipe,
    ).length ?? 0;
  return (
    <div className="session-toolbar">
      <div className="toolbar-row">
      <div className="session-toolbar-left">
        {Object.values(s.counts ?? {}).some(Boolean) && <VerdictSummary counts={s.counts} />}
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
          <button
            disabled={sending || analyzeBlocked}
            title={analyzeBlocked ? "Hoàn tất kiểm tra môi trường trước" : undefined}
            onClick={async () => {
              setSending(true);
              try {
                await act("/analyze", { baseRevision: s.revision });
              } finally {
                setSending(false);
              }
            }}
          >
            {sending ? "Đang gửi yêu cầu…" : s.phase === "REVIEW" ? "Phân tích lại" : "Phân tích Excel"}
          </button>
        )}
        {s.phase === "REVIEW" && missingRecipes > 0 && (
          <button
            disabled={preparing}
            title="AI soạn recipe Hybrid cho các testcase đã sẵn sàng, lần lượt từng case"
            onClick={async () => {
              setPreparing(true);
              try {
                await act("/hybrid/prepare", { baseRevision: s.revision });
              } finally {
                setPreparing(false);
              }
            }}
          >
            {preparing ? "Đang gửi yêu cầu…" : `Soạn recipe Hybrid (${missingRecipes})`}
          </button>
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
      </div>
      </div>
      {s.phase === "REVIEW" && (
        <ApprovalGateBar s={s} act={act} events={events} />
      )}
    </div>
  );
}
function Detail({ id }: { id: string }) {
  const [aiOverride, setAiOverride] = useState<boolean | null>(null);
  const [replacing, setReplacing] = useState(false);
  const [envOk, setEnvOk] = useState<boolean | null>(null);
  const onEnv = useCallback((ok: boolean) => setEnvOk(ok), []);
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
  const feed = useAiActivity(activity);
  if (!s) return <p>{error || "Đang tải phiên…"}</p>;
  const needsAttention = Boolean(s.pendingPermissions?.length);
  const showAi = aiOverride ?? needsAttention;
  const working = ["ANALYZING", "PREPARING", "RUNNING"].includes(s.phase);
  return (
    <div className="session-page">
      <div className="session-header">
        <div className="session-header-title">
          <h1>{s.workbook?.filename || id}</h1>
          <PhaseBadge value={s.phase} />
        </div>
        <div className="session-meta-line">
          <WorkbookMeta s={s} />
          <small className="session-meta">
            {s.workspaceRef} · {s.odooProfile}
          </small>
          {["DRAFT", "REVIEW"].includes(s.phase) && s.workbook && (
            <button type="button" className="link-btn" onClick={() => setReplacing(!replacing)}>
              {replacing ? "Hủy đổi file" : "Đổi file"}
            </button>
          )}
        </div>
      </div>
      <PhaseStepper s={s} envOk={envOk === true} />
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
          analyzeBlocked={s.phase === "DRAFT" && envOk !== true}
        />
        {["DRAFT", "REVIEW"].includes(s.phase) && (replacing || !s.workbook) && (
          <form
            className="row upload-row"
            onSubmit={(e) => {
              e.preventDefault();
              const file = new FormData(e.currentTarget).get("file") as File;
              void run(async () => {
                await uploadWorkbook(id, file, s.revision);
                set("");
                setReplacing(false);
                await reload();
              });
            }}
          >
            <WorkbookUploader />
            <button>Tải lên</button>
          </form>
        )}
        {s.phase === "DRAFT" && s.workbook && <EnvCheck sessionId={id} onResult={onEnv} />}
        {s.phase === "ANALYZING" && (
          <AnalysisProgress s={s} activity={feed} onStop={() => void act("/stop")} />
        )}
        {["PREPARING", "RUNNING", "TRIAGE", "STOPPED", "DONE"].includes(s.phase) && <RunSummary s={s} />}
        {(s.phase !== "DRAFT" || (s.cases?.length ?? 0) > 0) && (
          <div className="studio is-ai-hidden">
            <Cases session={s} events={events} act={act} error={error} />
          </div>
        )}
      </fieldset>
      {showAi && (
        <section className="ai-chat-window" aria-label="Trợ lý AI">
          <header>
            <strong>Trợ lý AI</strong>
            <button type="button" className="link-btn" onClick={() => setAiOverride(false)} aria-label="Đóng Trợ lý AI">
              <X size={16} />
            </button>
          </header>
          <LiveAiPanel activity={activity} session={s} act={act} />
        </section>
      )}
      <button
        type="button"
        className={"ai-fab" + (showAi ? " is-open" : "") + (working ? " is-working" : "") + (needsAttention ? " needs-attention" : "")}
        aria-label={showAi ? "Đóng Trợ lý AI" : "Mở Trợ lý AI"}
        aria-pressed={showAi}
        onClick={() => setAiOverride(!showAi)}
      >
        {showAi ? <X size={22} /> : <MessageCircle size={22} />}
      </button>
    </div>
  );
}
export function SessionDetailPage() {
  const id = useParams().id!;
  return <Detail key={id} id={id} />;
}
