import {
  Link,
  NavLink,
  Outlet,
  useParams,
  useOutletContext,
} from "react-router-dom";
import {
  ArrowLeft,
  BookOpen,
  Cable,
  Network,
  Terminal,
  Users,
} from "lucide-react";
import { useResource } from "../../shared/api/useResource";
import type { Models } from "../../shared/api/types";
import { DataTable, EmptyState, Select } from "../../shared/components";

type Workspace = Models["WorkspaceView"];

const NAV_TABS = [
  { path: "connection", title: "Kết nối", Icon: Cable },
  { path: "profiles", title: "Tài khoản Odoo", Icon: Users },
  { path: "knowledge", title: "Kiến thức", Icon: BookOpen },
  { path: "sitemap", title: "Sơ đồ & BD", Icon: Network },
  { path: "commands", title: "Lệnh tùy chỉnh", Icon: Terminal },
];

export function WorkspaceList() {
  const { data, error } = useResource<Workspace[]>("/workspaces");
  return (
    <div className="stack">
      <div className="page-head">
        <div className="page-head-copy">
          <h1>Workspace</h1>
          <p className="page-sub">
            Quản lý kết nối môi trường Odoo, tài khoản kiểm thử, sơ đồ màn hình và thư viện lệnh.
          </p>
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      {data ? (
        <DataTable
          rows={data}
          rowKey={(w) => w.id}
          empty={<EmptyState title="Chưa tìm thấy workspace OQA" />}
          columns={[
            {
              title: "Workspace",
              cell: (w) => (
                <Link to={encodeURIComponent(w.id) + "/connection"}>
                  <strong>{w.id}</strong>
                </Link>
              ),
            },
            {
              title: "Môi trường",
              cell: (w) => (
                <div className="row" style={{ gap: 6 }}>
                  {Object.keys(w.envs).map((env) => (
                    <span key={env} className="sitemap-tag">
                      {env}
                      {w.envs[env]?.db ? ` · ${w.envs[env]?.db}` : ""}
                    </span>
                  ))}
                </div>
              ),
            },
            {
              title: "Tài khoản",
              cell: (w) => `${w.profiles.length} tài khoản`,
            },
            {
              title: "Truy cập nhanh",
              cell: (w) => (
                <div className="row" style={{ gap: 8 }}>
                  <Link className="btn" to={w.id + "/sitemap"}>
                    <Network aria-hidden="true" />
                    Sơ đồ
                  </Link>
                  <Link className="btn" to={w.id + "/commands"}>
                    <Terminal aria-hidden="true" />
                    Thư viện lệnh
                  </Link>
                </div>
              ),
            },
          ]}
        />
      ) : (
        !error && <div className="panel">Đang tải danh sách workspace…</div>
      )}
    </div>
  );
}

export function useWorkspace() {
  return useOutletContext<{
    ws: Workspace;
    path: string;
    reload: () => Promise<Workspace | undefined>;
  }>();
}

export function WorkspaceSettingsPage() {
  const { id } = useParams(),
    path = "/workspaces/" + encodeURIComponent(id!);
  const { data: ws, error, reload } = useResource<Workspace>(path);

  return (
    <div className="stack">
      <section className="ws-header-card">
        <div className="ws-header-top">
          <div className="ws-title-group">
            <Link to="/workspaces" className="back-pill">
              <ArrowLeft size={15} aria-hidden="true" />
              Workspace
            </Link>
            <h1>{id}</h1>
          </div>
          {ws && (
            <div className="ws-meta-pills">
              <span className="ws-meta-pill">
                {Object.keys(ws.envs).length} môi trường
              </span>
              <span className="ws-meta-pill">
                {ws.profiles.length} tài khoản Odoo
              </span>
              <span className="ws-meta-pill">
                {ws.workers ?? 1} worker
              </span>
            </div>
          )}
        </div>
        <nav className="workspaceLinks" aria-label="Mục cấu hình workspace">
          {NAV_TABS.map(({ path: tabPath, title, Icon }) => (
            <NavLink key={tabPath} to={tabPath} className="workspace-tab">
              <Icon aria-hidden="true" />
              {title}
            </NavLink>
          ))}
        </nav>
      </section>

      {error && <p role="alert">{error}</p>}
      {ws && ws.id === id ? (
        <Outlet key={id} context={{ ws, path, reload }} />
      ) : (
        !error && <div className="panel">Đang tải cấu hình workspace…</div>
      )}
    </div>
  );
}

export function OdooSelector() {
  const { ws } = useWorkspace();
  return (
    <div className="split">
      <label>
        Môi trường
        <Select
          name="odooEnv"
          required
          options={Object.keys(ws.envs).map((k) => ({
            value: k,
            label: k,
            meta: ws.envs[k]?.db || undefined,
          }))}
        />
      </label>
      <label>
        Tài khoản Odoo
        <Select
          name="odooProfile"
          required
          options={ws.profiles.map((p) => ({
            value: p.name,
            label: p.name,
            meta: p.login || undefined,
          }))}
        />
      </label>
    </div>
  );
}
