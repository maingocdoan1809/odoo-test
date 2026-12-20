import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import type { Models } from "../../shared/api/types";
import { artifactUrl } from "../../shared/api/httpClient";
import { useAction, useResource, mutate } from "../../shared/api/useResource";
import { Select } from "../../shared/components";
import {
  OdooSelector,
  useWorkspace,
} from "../workspaces/WorkspaceSettingsPage";
type Recording = Models["Recording"];
function RecordedEventList({ artifact }: { artifact: string }) {
  const { run, error, busy } = useAction();
  const [lines, set] = useState<string[]>();
  return (
    <>
      <div className="row">
        <button
          disabled={busy}
          onClick={() =>
            run(async () => {
              const response = await fetch(artifactUrl(artifact));
              if (!response.ok) throw Error("Không tải được bản ghi.");
              const text = await response.text();
              let parsed: unknown;
              try {
                parsed = JSON.parse(text);
              } catch {
                parsed = text
                  .trim()
                  .split("\n")
                  .map((line) => JSON.parse(line));
              }
              const events = Array.isArray(parsed)
                ? parsed
                : (parsed as { events?: unknown[] })?.events;
              if (!Array.isArray(events))
                throw Error("Không có danh sách thao tác trong artifact.");
              set(
                events.map(
                  (e) =>
                    [
                      e?.kind || e?.action || e?.type,
                      e?.model,
                      e?.field || e?.label,
                    ]
                      .filter((v) => typeof v === "string")
                      .join(" · ") || "Thao tác",
                ),
              );
            })
          }
        >
          Xem thao tác
        </button>
        <a href={artifactUrl(artifact)} download>
          Tải bản ghi
        </a>
      </div>
      {error && <p role="alert">{error}</p>}
      <ol>
        {lines?.map((v, i) => (
          <li key={i}>{v}</li>
        ))}
      </ol>
    </>
  );
}
export function RecorderControlBar({ refresh }: { refresh: () => void }) {
  const { ws } = useWorkspace(),
    [params] = useSearchParams();
  const ai = useResource<Models["AiProfile"][]>("/ai-profiles");
  const storage = "studio:recording:" + ws.id;
  const [id, setId] = useState(() => sessionStorage.getItem(storage) || "");
  const [record, set] = useState<Recording>(),
    [job, accept] = useState("");
  const { run, busy, error } = useAction();
  const endpoint = "/recordings/" + encodeURIComponent(id);
  return (
    <section className="panel stack">
      <h2>Ghi thao tác</h2>
      {!id ? (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            void run(async () => {
              const result = await mutate<Recording>("/recordings", {
                workspaceRef: ws.id,
                odooProfile: String(f.get("odooProfile")),
                odooEnv: String(f.get("odooEnv")),
                aiProfileId: String(f.get("ai")) || undefined,
                screenRef: String(f.get("screen")) || undefined,
              } satisfies Models["RecordingStart"]);
              if (!result) throw Error("Thiếu mã bản ghi");
              setId(result.id);
              sessionStorage.setItem(storage, result.id);
            });
          }}
        >
          <OdooSelector />
          <div className="split">
            <label>
              XML ID màn hình
              <input name="screen" defaultValue={params.get("screen") ?? ""} />
            </label>
            <label>
              Profile AI
              <Select
                name="ai"
                defaultValue=""
                placeholder="Chọn sau"
                options={[
                  { value: "", label: "Chọn sau" },
                  ...(ai.data ?? [])
                    .filter((p) => p.enabled !== false)
                    .map((p) => ({
                      value: p.id,
                      label: p.name,
                      meta: p.provider,
                    })),
                ]}
              />
            </label>
          </div>
          {ai.error && <p role="alert">{ai.error}</p>}
          <button disabled={busy}>
            Bắt đầu ghi trong trình duyệt
          </button>
        </form>
      ) : !record ? (
        <div className="row">
          Bản ghi {id}
          <button
            disabled={busy}
            onClick={() =>
              run(async () => {
                const stopped = await mutate<Recording>(endpoint + "/stop");
                if (stopped) {
                  set(stopped);
                  sessionStorage.removeItem(storage);
                }
              })
            }
          >
            Dừng ghi
          </button>
        </div>
      ) : (
        <>
          <small>
            {record.id} · {record.status}
          </small>
          {record.artifactId && (
            <RecordedEventList artifact={record.artifactId} />
          )}
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              const body = Object.fromEntries(new FormData(e.currentTarget));
              void run(async () => {
                const job = await mutate<Models["JobAccepted"]>(
                  endpoint + "/draft",
                  body,
                );
                if (job) {
                  accept(job.jobId);
                  refresh();
                }
              });
            }}
          >
            <label>
              Mã lệnh
              <input required name="commandKey" />
            </label>
            <label>
              Hướng dẫn AI
              <textarea name="instructions" />
            </label>
            <div className="row">
              <button disabled={busy || !!job}>Tạo template nháp</button>
              <button
                type="button"
                onClick={() => {
                  setId("");
                  set(undefined);
                  accept("");
                }}
              >
                Ghi lượt khác
              </button>
            </div>
          </form>
          {job && (
            <p role="status">
              Đã gửi yêu cầu {job}. Làm mới thư viện để xem bản nháp.
            </p>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
