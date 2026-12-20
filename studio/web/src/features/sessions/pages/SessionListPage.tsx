import { FilterGroup } from "../../../shared/components/FilterGroup";
import { VerdictCounts } from "../components/VerdictCounts";
import { useSearchParams, Link } from "react-router-dom";
import {
  Bot,
  FileSpreadsheet,
  FolderKanban,
  PanelsTopLeft,
  Plus,
  RefreshCw,
  Search,
} from "lucide-react";
import { useResource } from "../../../shared/api/useResource";
import type { Models } from "../../../shared/api/types";
import {
  DataTable,
  EmptyState,
  PhaseBadge,
  Select,
} from "../../../shared/components";
import { useSessionQuery } from "../../../app/routes";

export function SessionListPage() {
  const { data, error, reload } = useResource<Models["SessionSummary"][]>(
    "/sessions",
    15000,
  );
  const { filter, update } = useSessionQuery();
  const [params, change] = useSearchParams();
  const ai = useResource<Models["AiProfile"][]>("/ai-profiles");
  const ws = useResource<Models["WorkspaceView"][]>("/workspaces");

  const provider = (s: Models["SessionSummary"]) =>
    ai.data?.find((a) => a.id === s.aiProfileId)?.provider || "";

  const filters = [
    {
      key: "workspace",
      label: "Workspace",
      get: (s: Models["SessionSummary"]) => s.workspaceRef,
    },
    { key: "provider", label: "AI", get: provider },
    {
      key: "phase",
      label: "Trạng thái",
      get: (s: Models["SessionSummary"]) => s.phase,
    },
  ];

  const rows = data?.filter(
    (s) =>
      filters.every(
        (f) => !params.get(f.key) || params.get(f.key) === f.get(s),
      ) &&
      [s.workspaceRef, s.workbook?.filename, s.id, s.phase]
        .join(" ")
        .toLowerCase()
        .includes(filter.toLowerCase()),
  );

  const loggedInAi = (ai.data ?? []).filter(
    (a) => a.enabled !== false && a.probe?.status === "logged_in",
  ).length;
  const totalAi = (ai.data ?? []).filter((a) => a.enabled !== false).length;

  return (
    <div className="stack">
      <div className="page-head">
        <div className="page-head-copy">
          <h1>Phiên kiểm thử</h1>
          <p className="page-sub">
            Theo dõi workbook Excel, duyệt kế hoạch AI và xem bằng chứng từng case Odoo.
          </p>
        </div>
        <div className="row">
          <button type="button" onClick={reload}>
            <RefreshCw aria-hidden="true" />
            Làm mới
          </button>
        </div>
      </div>

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-meta">
            <span className="kpi-label">Phiên kiểm thử</span>
            <span className="kpi-value">{data ? data.length : "—"}</span>
            <span className="kpi-note">
              {rows && data && rows.length !== data.length
                ? `Đang lọc ${rows.length} phiên`
                : "Tất cả phiên đã lưu cục bộ"}
            </span>
          </div>
          <span className="kpi-icon" aria-hidden="true">
            <PanelsTopLeft />
          </span>
        </div>

        <Link to="/workspaces" className="kpi-card">
          <div className="kpi-meta">
            <span className="kpi-label">Workspace Odoo</span>
            <span className="kpi-value">{ws.data ? ws.data.length : "—"}</span>
            <span className="kpi-note">
              {ws.data?.length
                ? ws.data.map((w) => w.id).slice(0, 3).join(", ")
                : "Cấu hình kết nối & sơ đồ màn hình"}
            </span>
          </div>
          <span className="kpi-icon" aria-hidden="true">
            <FolderKanban />
          </span>
        </Link>

        <Link to="/settings/ai" className="kpi-card">
          <div className="kpi-meta">
            <span className="kpi-label">AI CLI sẵn sàng</span>
            <span className="kpi-value">
              {ai.data ? `${loggedInAi}/${totalAi}` : "—"}
            </span>
            <span className="kpi-note">
              Agy · Claude Code · Codex đăng nhập cục bộ
            </span>
          </div>
          <span className="kpi-icon" aria-hidden="true">
            <Bot />
          </span>
        </Link>
      </div>

      <div className="filter-bar">
        <div className="search-wrap">
          <Search aria-hidden="true" />
          <input
            type="search"
            aria-label="Tìm phiên"
            placeholder="Tìm tệp, phiên, workspace…"
            value={filter}
            onChange={(e) => update("filter", e.target.value)}
          />
        </div>
        <FilterGroup count={filters.filter((f) => params.get(f.key)).length} reset={() => {
          const next = new URLSearchParams(params);
          filters.forEach((f) => next.delete(f.key));
          change(next);
        }}>
          {filters.map((f) => (
            <Select
              key={f.key}
              ariaLabel={f.label}
              value={params.get(f.key) || ""}
              placeholder={f.label}
              options={[
                { value: "", label: `Tất cả ${f.label.toLowerCase()}` },
                ...[...new Set(data?.map(f.get).filter(Boolean))].map((v) => ({
                  value: v,
                  label: v,
                })),
              ]}
              onChange={(nextVal) => {
                const next = new URLSearchParams(params);
                if (nextVal) next.set(f.key, nextVal);
                else next.delete(f.key);
                change(next);
              }}
            />
          ))}
        </FilterGroup>
      </div>

      {error && <p role="alert">{error}</p>}

      {!rows ? (
        !error && <div className="panel">Đang tải danh sách phiên…</div>
      ) : rows.length ? (
        <DataTable
          rows={rows}
          rowKey={(s) => s.id}
          columns={[
            {
              title: "Phiên",
              cell: (s) => (
                <Link to={"/sessions/" + s.id}>
                  {s.workbook?.filename || s.id}
                  <small>
                    {s.odooProfile} · {s.odooEnv}
                  </small>
                </Link>
              ),
            },
            { title: "Workspace", cell: (s) => <code>{s.workspaceRef}</code> },
            { title: "AI", cell: (s) => s.aiModel || provider(s) || s.aiProfileId },
            {
              title: "Trạng thái",
              cell: (s) => <PhaseBadge value={s.phase} />,
            },
            {
              title: "Kết quả",
              cell: (s) => <VerdictCounts id={s.id} />,
            },
            {
              title: "Cập nhật",
              cell: (s) =>
                new Date(
                  s.updatedAt < 1e12 ? s.updatedAt * 1000 : s.updatedAt,
                ).toLocaleString("vi-VN"),
            },
          ]}
        />
      ) : (
        <EmptyState
          icon={<FileSpreadsheet />}
          title={filter ? "Không tìm thấy phiên" : "Chưa có phiên kiểm thử"}
          description={
            filter
              ? "Thử xóa từ khóa hoặc bộ lọc để xem toàn bộ phiên đã tạo."
              : "Tải lên một file Excel testcase để AI phân tích, lên kế hoạch và tự động chạy kiểm thử trên Odoo."
          }
        >
          <Link className="primary" to="/sessions/new">
            <Plus aria-hidden="true" />
            Tạo phiên từ Excel
          </Link>
          {!filter && (
            <div className="empty-steps">
              <div className="empty-step">
                <strong>1. Chọn Workspace & AI</strong>
                <span>Kết nối môi trường Odoo và chọn profile AI CLI đã đăng nhập.</span>
              </div>
              <div className="empty-step">
                <strong>2. Tải workbook Excel</strong>
                <span>AI đọc testcase, đối chiếu Sitemap & quy tắc BD của dự án.</span>
              </div>
              <div className="empty-step">
                <strong>3. Duyệt & chạy tự động</strong>
                <span>Theo dõi tiến độ realtime, chụp ảnh bằng chứng và xuất Excel kết quả.</span>
              </div>
            </div>
          )}
        </EmptyState>
      )}
    </div>
  );
}
