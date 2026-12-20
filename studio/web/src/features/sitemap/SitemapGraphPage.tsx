import { FilterGroup } from "../../shared/components/FilterGroup";
import { useState, useMemo } from "react";
import { ArrowLeft, RefreshCw } from "lucide-react";
import { useWorkspace } from "../workspaces/WorkspaceSettingsPage";
import { mutate, useAction, useResource } from "../../shared/api/useResource";
import type { Models } from "../../shared/api/types";
import { DataTable, Select, Tabs } from "../../shared/components";
import { appGroups, screens, type Screen } from "./graph";
import { SitemapCanvas } from "./SitemapCanvas";
import { ScreenInspectorDrawer } from "./ScreenInspectorDrawer";

type View = Models["SitemapView"];

export default function SitemapGraphPage() {
  const { ws } = useWorkspace();
  const [profile, pick] = useState(ws.profiles[0]?.name || "");
  if (!profile) {
    return (
      <div className="panel empty">
        <p>Thêm tài khoản Odoo ở tab Tài khoản để xem sơ đồ màn hình.</p>
      </div>
    );
  }
  return (
    <Sitemap
      key={profile}
      profile={profile}
      onProfileChange={pick}
    />
  );
}

function Sitemap({
  profile,
  onProfileChange,
}: {
  profile: string;
  onProfileChange: (next: string) => void;
}) {
  const { ws, path } = useWorkspace();
  const url = path + "/sitemap";
  const { data, error } = useResource<View>(
    url + "?profile=" + encodeURIComponent(profile),
  );
  const [fresh, set] = useState<View>(),
    [q, filter] = useState(""),
    [model, pickModel] = useState(""),
    [selectedApp, setSelectedApp] = useState<string>(""),
    [onlyMenu, setOnlyMenu] = useState(true),
    [selected, open] = useState<Screen>(),
    [mode, switchMode] = useState(() =>
      window.matchMedia?.("(max-width: 960px)").matches ? "Danh sách" : "Sơ đồ",
    );
  const { run, busy, error: failure } = useAction();
  const view = fresh ?? data;

  const all = useMemo(() => (view ? screens(view) : []), [view]);
  const menuCount = useMemo(() => all.filter((s) => s.hasMenu).length, [all]);
  const scoped = useMemo(
    () => (onlyMenu && menuCount > 0 ? all.filter((s) => s.hasMenu) : all),
    [all, onlyMenu, menuCount],
  );
  const groups = useMemo(() => appGroups(scoped), [scoped]);

  const searching = Boolean(q.trim() || model);
  const rows = useMemo(() => {
    const base = searching ? all : scoped;
    return base.filter(
      (s) =>
        (!model || model === s.model) &&
        (searching || !selectedApp || s.app === selectedApp) &&
        [s.title, s.ref, s.menu, s.model, s.app]
          .join(" ")
          .toLowerCase()
          .includes(q.trim().toLowerCase()),
    );
  }, [all, scoped, searching, model, selectedApp, q]);

  const showOverview = !searching && !selectedApp && groups.length > 1;

  return (
    <div className="stack">
      <div className="panel sitemap-toolbar">
        <form
          className="sitemap-toolbar-group"
          onSubmit={(e) => {
            e.preventDefault();
            const env = new FormData(e.currentTarget).get("env");
            void run(async () => {
              set(await mutate<View>(url + "/refresh", { profile, env }));
              pickModel("");
              filter("");
              setSelectedApp("");
            });
          }}
        >
          <Select
            ariaLabel="Tài khoản Odoo"
            value={profile}
            onChange={onProfileChange}
            options={ws.profiles.map((p) => ({
              value: p.name,
              label: p.name,
              meta: p.login || undefined,
            }))}
          />
          <Select
            ariaLabel="Môi trường"
            name="env"
            required
            options={Object.keys(ws.envs).map((k) => ({
              value: k,
              label: k,
              meta: ws.envs[k]?.db || undefined,
            }))}
          />
          <button disabled={busy}>
            <RefreshCw className={busy ? "spin" : ""} aria-hidden="true" />
            {busy ? "Đang tải…" : "Tải lại từ Odoo"}
          </button>
        </form>

        <div className="sitemap-toolbar-group">
          <input
            type="search"
            aria-label="Tìm màn hình trong sitemap"
            className="sitemap-search"
            placeholder="Tìm menu, màn hình, XML ID…"
            value={q}
            onChange={(e) => filter(e.target.value)}
          />
          <FilterGroup count={Number(Boolean(model)) + Number(!onlyMenu)} reset={() => { pickModel(""); setOnlyMenu(true); }}>
            <Select
              ariaLabel="Model"
              value={model}
              onChange={pickModel}
              searchable
              options={[
                { value: "", label: "Tất cả model" },
                ...[...new Set(all.map((s) => s.model).filter(Boolean))]
                  .sort()
                  .map((v) => ({ value: v, label: v })),
              ]}
            />
            {menuCount > 0 && menuCount < all.length && (
              <button
                type="button"
                aria-pressed={!onlyMenu}
                onClick={() => {
                  setOnlyMenu((v) => !v);
                  setSelectedApp("");
                }}
              >
                {onlyMenu
                  ? `Có menu (${menuCount})`
                  : `Tất cả action (${all.length})`}
              </button>
            )}
          </FilterGroup>
          <Tabs
            items={["Sơ đồ", "Danh sách"]}
            value={mode}
            onSelect={switchMode}
          />
        </div>
      </div>

      {(failure || (!fresh && error)) && (
        <p role="alert">{failure || error}</p>
      )}

      {view?.diff && (
        <div className="panel sitemap-diff">
          <strong>Thay đổi sau khi tải lại</strong>
          <div className="row">
            {Object.entries(view.diff).map(([k, v]) => (
              <span key={k} className="badge">
                {k}: {v.length}
              </span>
            ))}
          </div>
        </div>
      )}

      {!all.length ? (
        <div className="panel empty">
          {view ? "Chưa có màn hình nào trong sitemap." : "Đang tải dữ liệu sơ đồ…"}
        </div>
      ) : (
        <div className="sitemap-workspace">
          <aside className="panel sitemap-rail" aria-label="Phân hệ Odoo">
            <div className="sitemap-rail-head">
              <strong>Phân hệ</strong>
              <small>
                {view?.version ? `Odoo ${view.version}` : ""} · {scoped.length}
              </small>
            </div>
            <div className="phone-app-picker">
              <Select
                ariaLabel="Phân hệ Odoo"
                value={searching ? "" : selectedApp}
                onChange={(name) => {
                  setSelectedApp(name);
                  filter("");
                  pickModel("");
                }}
                options={[
                  { value: "", label: "Tổng quan tất cả", meta: String(groups.length) },
                  ...groups.map((g) => ({ value: g.name, label: g.name, meta: String(g.count) })),
                ]}
              />
            </div>
            <div className="sitemap-rail-list">
              <button
                type="button"
                className={
                  "sitemap-rail-item" +
                  (!selectedApp && !searching ? " is-active" : "")
                }
                onClick={() => {
                  setSelectedApp("");
                  filter("");
                  pickModel("");
                }}
              >
                <span>Tổng quan tất cả</span>
                <span className="sitemap-count">{groups.length}</span>
              </button>
              {groups.map((g) => (
                <button
                  key={g.name}
                  type="button"
                  className={
                    "sitemap-rail-item" +
                    (selectedApp === g.name && !searching ? " is-active" : "")
                  }
                  onClick={() => {
                    setSelectedApp(g.name);
                    filter("");
                    pickModel("");
                  }}
                >
                  <span className="sitemap-rail-name">{g.name}</span>
                  <span className="sitemap-count">{g.count}</span>
                </button>
              ))}
            </div>
          </aside>

          <section className="sitemap-stage">
            <div className="sitemap-stage-bar">
              <div className="row">
                {(selectedApp || searching) && (
                  <button
                    type="button"
                    className="sitemap-back-btn"
                    onClick={() => {
                      setSelectedApp("");
                      filter("");
                      pickModel("");
                    }}
                  >
                    <ArrowLeft aria-hidden="true" />
                    Tổng quan
                  </button>
                )}
                <strong>
                  {searching
                    ? `Kết quả lọc (${rows.length} màn hình)`
                    : selectedApp
                      ? `${selectedApp} · ${rows.length} màn hình`
                      : `Tổng quan ${ws.id} · ${groups.length} phân hệ`}
                </strong>
              </div>
              <small>
                {showOverview
                  ? "Nhấn vào một phân hệ để mở cây màn hình"
                  : "Nhấn vào một màn hình để xem thông số và gắn quy tắc BD"}
              </small>
            </div>

            {!rows.length ? (
              <div className="panel empty">Không tìm thấy màn hình phù hợp.</div>
            ) : mode === "Sơ đồ" ? (
              <SitemapCanvas
                key={`${selectedApp}|${model}|${q}|${onlyMenu}|${rows.length}`}
                workspaceName={ws.id}
                version={view?.version}
                rows={rows}
                overview={showOverview}
                diff={view?.diff}
                open={open}
                onSelectApp={setSelectedApp}
              />
            ) : (
              <DataTable
                rows={rows}
                rowKey={(s) => s.ref}
                onRowClick={open}
                columns={[
                  { title: "Màn hình", cell: (s) => s.title },
                  { title: "Phân hệ", cell: (s) => s.app },
                  { title: "Menu", cell: (s) => s.menu || "—" },
                  { title: "Model", cell: (s) => <code>{s.model || "—"}</code> },
                  { title: "XML ID", cell: (s) => <code>{s.ref}</code> },
                ]}
              />
            )}
          </section>
        </div>
      )}

      {selected && (
        <ScreenInspectorDrawer
          screen={selected}
          close={() => open(undefined)}
        />
      )}
    </div>
  );
}
