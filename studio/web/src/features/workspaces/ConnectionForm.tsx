import { useState } from "react";
import { CheckCircle2, Plus, ShieldCheck } from "lucide-react";
import type { Models } from "../../shared/api/types";
import { useAction, mutate } from "../../shared/api/useResource";
import { useWorkspace } from "./WorkspaceSettingsPage";

export function ConnectionForm() {
  const { ws, path, reload } = useWorkspace();
  const { run, error, busy } = useAction();
  const [rows, set] = useState(Object.keys(ws.envs)),
    [checks, show] = useState<Models["WorkspaceCheck"][]>(),
    [saved, mark] = useState(false);

  return (
    <form
      className="panel stack connection-card"
      onChange={() => mark(false)}
      onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        void run(async () => {
          const envs: Models["WorkspaceView"]["envs"] = {};
          rows.forEach((_, i) => {
            const name = String(f.get("env" + i)).trim();
            if (!name || name in envs)
              throw Error("Tên môi trường trống hoặc trùng.");
            const url = new URL(String(f.get("url" + i)));
            if (
              !["http:", "https:"].includes(url.protocol) ||
              url.username ||
              url.password
            )
              throw Error("Dùng URL HTTP hoặc HTTPS không chứa mật khẩu.");
            envs[name] = {
              url: url.href,
              db: String(f.get("db" + i) ?? ""),
            };
          });
          await mutate(
            path,
            { envs, workers: Number(f.get("workers")) },
            "PATCH",
          );
          await reload();
          set(Object.keys(envs));
          mark(true);
          show(undefined);
        });
      }}
    >
      <div className="section-head">
        <div className="section-head-copy">
          <h2>Kết nối Odoo</h2>
          <small>
            Khai báo URL, database đích và số luồng trình duyệt chạy song song cho workspace này.
          </small>
        </div>
        <button
          type="button"
          onClick={() => {
            set([...rows, ""]);
            mark(false);
          }}
        >
          <Plus aria-hidden="true" />
          Thêm môi trường
        </button>
      </div>

      <div className="stack">
        {rows.map((k, i) => (
          <div className="env-row-grid" key={i}>
            <label>
              Môi trường
              <input
                required
                readOnly={!!k}
                name={"env" + i}
                placeholder="main / staging"
                defaultValue={k}
              />
            </label>
            <label>
              URL Odoo
              <input
                required
                type="url"
                name={"url" + i}
                placeholder="http://localhost:8069"
                defaultValue={ws.envs[k]?.url}
              />
            </label>
            <label>
              Database
              <input
                name={"db" + i}
                placeholder="ten_db_odoo"
                defaultValue={ws.envs[k]?.db ?? ""}
              />
            </label>
          </div>
        ))}
      </div>

      <div className="worker-row">
        <label className="worker-field">
          Số worker
          <input
            name="workers"
            type="number"
            min={1}
            max={16}
            required
            defaultValue={ws.workers ?? 1}
          />
        </label>
        <small>
          Khuyến nghị 2–4 worker trên máy cục bộ để tránh quá tải trình duyệt Chromium.
        </small>
      </div>

      <div className="action-footer">
        <button disabled={busy} className="primary">
          Lưu kết nối
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            run(async () =>
              show(await mutate<Models["WorkspaceCheck"][]>(path + "/check")),
            )
          }
        >
          <ShieldCheck aria-hidden="true" />
          Kiểm tra cấu hình đã lưu
        </button>
        {saved && (
          <span className="saved-chip row" style={{ gap: 5 }}>
            <CheckCircle2 size={14} aria-hidden="true" />
            Đã lưu
          </span>
        )}
      </div>

      {error && <p role="alert">{error}</p>}
      {checks?.length ? (
        <div className="stack">
          {checks.map((c) => (
            <div
              key={c.env + ":" + c.profile}
              role={c.ok ? "status" : "alert"}
            >
              {c.ok ? "✓" : "⚠"} {c.env} · {c.profile} — {c.detail}
            </div>
          ))}
        </div>
      ) : null}
    </form>
  );
}
