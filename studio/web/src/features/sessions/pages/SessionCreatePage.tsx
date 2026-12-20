import { ModelPicker } from "../components/ModelPicker";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowLeft, FileSpreadsheet } from "lucide-react";
import {
  mutate,
  useAction,
  useResource,
} from "../../../shared/api/useResource";
import { uploadWorkbook } from "../../../shared/api/httpClient";
import type { Models } from "../../../shared/api/types";
import { Select } from "../../../shared/components";

export function WorkbookUploader() {
  return (
    <div className="upload-dropzone">
      <label>
        <span className="row" style={{ gap: 7 }}>
          <FileSpreadsheet size={16} aria-hidden="true" />
          Thả tệp Excel vào ô bên dưới hoặc chọn tệp
        </span>
        <input
          required
          name="file"
          type="file"
          accept=".xlsx,.xlsm"
          onChange={(e) => {
            const input = e.target;
            const file = input.files?.[0];
            input.setCustomValidity(
              file && (!file.size || !/[.]xls[xm]$/i.test(file.name))
                ? "Chọn tệp Excel có dữ liệu."
                : "",
            );
            input.reportValidity();
          }}
        />
        <small>Hỗ trợ định dạng .xlsx và .xlsm theo mẫu testcase OQA.</small>
      </label>
    </div>
  );
}

export function SessionCreatePage() {
  const ws = useResource<Models["WorkspaceView"][]>("/workspaces"),
    ai = useResource<Models["AiProfile"][]>("/ai-profiles");
  const [workspace, select] = useState(""),
    [profile, pick] = useState("");
  const current = ws.data?.find((w) => w.id === workspace),
    agent = ai.data?.find((a) => a.id === profile);
  const { run, error, busy } = useAction(),
    go = useNavigate();

  return (
    <div className="stack narrow">
      <div className="page-head">
        <div className="page-head-copy">
          <div className="row" style={{ marginBottom: 4 }}>
            <Link to="/sessions" className="back-pill">
              <ArrowLeft size={15} aria-hidden="true" />
              Phiên kiểm thử
            </Link>
          </div>
          <h1>Tạo phiên kiểm thử</h1>
          <p className="page-sub">
            Chọn môi trường Odoo, AI CLI thực thi và tải lên file Excel testcase.
          </p>
        </div>
      </div>

      <form
        className="panel stack"
        onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          void run(async () => {
            const session = await mutate<Models["SessionDetail"]>("/sessions", {
              workspaceRef: workspace,
              odooProfile: String(f.get("odoo")),
              odooEnv: String(f.get("env")),
              aiProfileId: profile,
              aiModel: String(f.get("model")) || undefined,
              aiEffort: String(f.get("effort")) || undefined,
            } satisfies Models["SessionCreate"]);
            if (!session) throw Error("Thiếu mã phiên");
            const path = "/sessions/" + session.id;
            try {
              const book = await uploadWorkbook(
                session.id,
                f.get("file") as File,
                session.revision,
              );
              if (!book) throw Error("Không nhận được phiên bản Excel");
              go(path);
            } catch (err) {
              go(path, { state: { warning: String(err) } });
            }
          });
        }}
      >
        <section className="form-section">
          <div className="form-section-title">
            <span className="step-index">1</span>
            Môi trường & tài khoản Odoo
          </div>
          <label>
            Workspace
            <Select
              required
              value={workspace}
              onChange={select}
              placeholder="Chọn workspace"
              emptyLabel="Chưa có workspace OQA"
              options={(ws.data ?? []).map((w) => ({
                value: w.id,
                label: w.id,
                meta: `${Object.keys(w.envs).length} env`,
              }))}
            />
          </label>
          <div className="split" key={workspace}>
            <label>
              Môi trường
              <Select
                required
                name="env"
                disabled={!current}
                emptyLabel={
                  current ? "Chưa có môi trường" : "Chọn workspace trước"
                }
                options={Object.keys(current?.envs ?? {}).map((v) => ({
                  value: v,
                  label: v,
                  meta: current?.envs[v]?.db || undefined,
                }))}
              />
            </label>
            <label>
              Tài khoản Odoo
              <Select
                required
                name="odoo"
                disabled={!current}
                emptyLabel={
                  current ? "Chưa có tài khoản" : "Chọn workspace trước"
                }
                options={(current?.profiles ?? []).map((p) => ({
                  value: p.name,
                  label: p.name,
                  meta: p.login || undefined,
                }))}
              />
            </label>
          </div>
        </section>

        <section className="form-section">
          <div className="form-section-title">
            <span className="step-index">2</span>
            Chọn AI CLI phân tích & chạy
          </div>
          <label>
            Profile AI
            <Select
              required
              value={profile}
              onChange={pick}
              placeholder="Chọn AI"
              emptyLabel="Chưa có profile AI"
              options={(ai.data ?? [])
                .filter((a) => a.enabled !== false)
                .map((a) => ({
                  value: a.id,
                  label: a.name,
                  meta: a.provider,
                }))}
            />
          </label>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <small>Dùng trực tiếp đăng nhập CLI sẵn có trên máy của bạn.</small>
            <Link to="/settings/ai">Quản lý đăng nhập AI</Link>
          </div>
          {agent && <ModelPicker agent={agent} key={agent.id} />}
          {agent?.probe?.status === "logged_out" && (
            <p role="alert">Hãy đăng nhập CLI trước khi tạo phiên.</p>
          )}
        </section>

        <section className="form-section">
          <div className="form-section-title">
            <span className="step-index">3</span>
            Workbook Testcase
          </div>
          <WorkbookUploader />
        </section>

        {(error || ws.error || ai.error) && (
          <p role="alert">{error || ws.error || ai.error}</p>
        )}

        <div className="action-footer">
          <button
            className="primary"
            disabled={busy || agent?.probe?.status === "logged_out"}
          >
            {busy ? "Đang tạo phiên…" : "Tạo phiên và tải Excel"}
          </button>
          <Link className="btn" to="/sessions">
            Hủy
          </Link>
        </div>
      </form>
    </div>
  );
}
