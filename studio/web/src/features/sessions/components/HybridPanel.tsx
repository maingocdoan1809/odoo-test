import { useEffect, useMemo, useState } from "react";
import { artifactUrl, request } from "../../../shared/api/httpClient";
import type { Models, SessionEvent } from "../../../shared/api/types";
import { ConfirmButton } from "../../../shared/components/ConfirmButton";
import type { Action } from "../hooks/useSession";

type CommandEvent = Extract<SessionEvent, { kind: "oqa.hybrid.command" }>;
type Props = {
  session: Models["SessionDetail"];
  item: Models["CaseView"];
  events: SessionEvent[];
  act: Action;
};

function json(value: unknown) {
  return JSON.stringify(value, null, 2);
}

function CommandDetails({ event }: { event: CommandEvent }) {
  const row = event.payload;
  const detail = row.detail ?? {};
  return (
    <details>
      <summary>{String(row.command?.id ?? "")} · {row.event} · {row.status} · rev {row.revision}</summary>
      {row.reason && <p role="status">{row.reason}</p>}
      {row.command && <><b>Input</b><pre>{json(row.command)}</pre></>}
      {row.result && <><b>Output</b><pre>{json(row.result)}</pre></>}
      {"before" in detail && "after" in detail ? (
        <dl>
          <dt>Locator trước</dt><dd>{json(detail.before)}</dd>
          <dt>Locator sau</dt><dd>{json(detail.after)}</dd>
        </dl>
      ) : Object.keys(detail).length > 0 && <pre>{json(detail)}</pre>}
      {row.artifactId && (
        <a href={artifactUrl(row.artifactId)} target="_blank" rel="noreferrer">
          <img loading="lazy" src={artifactUrl(row.artifactId)} alt={"Ảnh bước " + (row.command?.id ?? row.cursor)}
            style={{ maxWidth: "100%" }} />
        </a>
      )}
    </details>
  );
}

function CommandHistory({ session, item, events, act }: Props) {
  const [history, setHistory] = useState<CommandEvent[]>([]);
  const [error, setError] = useState("");
  const [attempt, choose] = useState("");
  const path = "/sessions/" + encodeURIComponent(session.id) + "/cases/" + encodeURIComponent(item.caseId) + "/hybrid/events";
  const streamed = useMemo(() => events.filter((e): e is CommandEvent =>
    e.kind === "oqa.hybrid.command" && e.payload.caseId === item.caseId), [events, item.caseId]);

  useEffect(() => {
    const abort = new AbortController();
    let cursor = 0;
    async function load() {
      try {
        const entries: CommandEvent[] = [];
        for (;;) {
          const page = await request<CommandEvent[]>(path + "?after=" + cursor, { signal: abort.signal });
          if (!page?.length) break;
          entries.push(...page);
          cursor = page[page.length - 1].id;
          if (page.length < 500) break;
        }
        if (!abort.signal.aborted) setHistory(entries);
      } catch (e) {
        if (!abort.signal.aborted) setError(String(e));
      }
    }
    void load();
    return () => abort.abort();
  }, [path, session.phase, session.eventCursor]);

  const rows = [...new Map([...history, ...streamed].map((event) => [event.id, event])).values()]
    .sort((a, b) => a.id - b.id);
  const choices = [...new Set(rows.map((event) => event.payload.nativeAttempt))].reverse();
  const selected = choices.includes(attempt) ? attempt : choices[0];
  const current = rows.filter((event) => event.payload.nativeAttempt === selected);
  const last = current.at(-1);
  const mayRegress = last?.payload.status === "PASS" && last.attemptId && session.phase === "DONE";
  return (
    <section className="panel stack" aria-label="Lệnh Hybrid">
      <h3>Lệnh Hybrid</h3>
      {error && <p role="alert">{error}</p>}
      {!!choices.length && (
        <label>
          Lượt chạy
          <select value={selected} onChange={(e) => choose(e.target.value)}>
            {choices.map((id) => <option key={id}>{id}</option>)}
          </select>
        </label>
      )}
      {last && <p role="status">{last.payload.status} · rev {last.payload.revision} · {last.payload.cursor} lệnh đã xử lý</p>}
      {session.phase === "RUNNING" && <button onClick={() => void act("/stop")}>Dừng</button>}
      {session.phase === "STOPPED" && <button onClick={() => void act("/resume")}>Tiếp tục lượt chạy</button>}
      {mayRegress && (
        <ConfirmButton message="Chạy lại recipe của lượt này trên một attempt mới, tắt AI?"
          onConfirm={() => act("/rerun", { caseIds: [item.caseId], regressionAttemptId: last.attemptId })}>
          Chạy hồi quy, tắt AI
        </ConfirmButton>
      )}
      {current.map((row) => <CommandDetails key={row.id} event={row} />)}
    </section>
  );
}

export function HybridPanel({ session, item, events, act }: Props) {
  const [draft, edit] = useState<string>();
  const [error, setError] = useState("");
  const editable = ["DRAFT", "REVIEW"].includes(session.phase);
  const path = "/cases/" + encodeURIComponent(item.caseId);
  const saved = item.hybridRecipe;
  async function save() {
    if (draft == null) return;
    let recipe: unknown;
    try {
      recipe = JSON.parse(draft);
    } catch {
      setError("Recipe phải là JSON hợp lệ.");
      return;
    }
    setError("");
    if (await act(path, { baseRevision: session.revision, hybridRecipe: recipe }, "PATCH")) edit(undefined);
  }

  return (
    <>
      {editable && (
        <label>
          Bộ chạy testcase
          <select aria-label="Bộ chạy testcase" value={item.runner ?? "python"} onChange={(e) => {
            edit(undefined);
            setError("");
            void act(path, { baseRevision: session.revision, runner: e.target.value }, "PATCH");
          }}>
            <option value="python">Python</option><option value="hybrid">Hybrid</option>
          </select>
        </label>
      )}
      {item.runner === "hybrid" && (
        <>
          {editable && (
            <section className="panel stack" aria-label="Recipe Hybrid">
              <h3>Recipe Hybrid</h3>
              <div className="row">
                <button disabled={session.phase !== "REVIEW" || !item.analysis || !item.selected}
                  onClick={() => void act(path + "/hybrid/prepare", { baseRevision: session.revision })}>
                  Nhờ AI soạn recipe
                </button>
                {draft == null && <button onClick={() => edit(json(saved ?? { commands: [], expected: {} }))}>
                  Chỉnh recipe
                </button>}
              </div>
              {draft !== undefined ? (
                <>
                  <textarea aria-label="Nội dung recipe Hybrid" rows={18} value={draft} onChange={(e) => edit(e.target.value)} />
                  {error && <p role="alert">{error}</p>}
                  <div className="row">
                    <button className="primary" onClick={() => void save()}>Kiểm tra và lưu recipe</button>
                    <button onClick={() => edit(undefined)}>Hủy chỉnh sửa</button>
                  </div>
                </>
              ) : saved ? (
                <details>
                  <summary>Recipe đã lưu · revision {item.revision}</summary>
                  <p>Nút duyệt phiên xác nhận bản recipe đã lưu.</p>
                  <pre>{json(saved)}</pre>
                </details>
              ) : <p>Cần lưu recipe trước khi duyệt chạy testcase Hybrid.</p>}
            </section>
          )}
          {!editable && <CommandHistory session={session} item={item} act={act} events={events} />}
        </>
      )}
    </>
  );
}
