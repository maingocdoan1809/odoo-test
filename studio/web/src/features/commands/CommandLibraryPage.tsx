import { FilterGroup } from "../../shared/components/FilterGroup";
import { ConfirmButton } from "../../shared/components/ConfirmButton";
import { useState } from "react";
import { Plus, RefreshCw, Search, Terminal } from "lucide-react";
import {
  DataTable,
  Drawer,
  StatusBadge,
  ConfirmDialog,
  Select,
} from "../../shared/components";
import { artifactUrl } from "../../shared/api/httpClient";
import { mutate, useResource, useAction } from "../../shared/api/useResource";
import type { Models } from "../../shared/api/types";
import {
  useWorkspace,
  OdooSelector,
} from "../workspaces/WorkspaceSettingsPage";
import { CommandEditor } from "./CommandEditor";
import { RecorderControlBar } from "./RecorderControlBar";
import { type Command, objectField, revisionUrl } from "./commands";

function RevisionDetail({
  item,
  close,
  done,
  edit,
}: {
  item: Command;
  close: () => void;
  done: (c: Command) => void;
  edit: () => void;
}) {
  const { ws } = useWorkspace(),
    { run, busy, error } = useAction();
  const [pending, ask] = useState<FormData>();
  const [job, set] = useState("");
  return (
    <Drawer
      title={item.commandKey + " @" + item.revision}
      onClose={close}
      footer={
        <>
          <button type="button" onClick={edit}>
            Tạo phiên bản mới
          </button>
          {item.status === "draft" && (
            <ConfirmButton
              disabled={busy}
              className="primary"
              message={"Xuất bản " + item.commandKey + " @" + item.revision + "?"}
              onConfirm={() =>
                run(async () => {
                  const c = await mutate<Command>(revisionUrl(item, "publish"));
                  if (c) done(c);
                })
              }
            >
              Xuất bản
            </ConfirmButton>
          )}
          <button type="button" onClick={close}>
            Đóng
          </button>
        </>
      }
    >
      <div className="stack">
        <div className="inspector-card">
          <div className="inspector-meta-row">
            <span className="inspector-label">Trạng thái</span>
            <StatusBadge value={item.status} />
          </div>
          <div className="inspector-meta-row">
            <span className="inspector-label">Phạm vi</span>
            <code>{item.scopeKey}</code>
          </div>
          {item.artifactId && (
            <div className="inspector-meta-row">
              <span className="inspector-label">Mã nguồn</span>
              <a href={artifactUrl(item.artifactId)} download>
                Tải mã nguồn
              </a>
            </div>
          )}
        </div>

        <details className="inspector-tech" open>
          <summary>Tương thích và tham số</summary>
          <pre>
            {JSON.stringify(
              {
                compatibility: item.compatibility,
                parameters: item.parameters,
              },
              null,
              2,
            )}
          </pre>
        </details>

        {item.status !== "retired" && (
          <form
            className="inspector-editor-card stack"
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              ask(f);
            }}
          >
            <h3>Chạy thử trên Odoo</h3>
            <OdooSelector />
            <label>
              Giá trị chạy thử JSON
              <textarea name="bindings" rows={3} defaultValue="{}" />
            </label>
            <button disabled={busy}>Kiểm tra và chạy thử</button>
          </form>
        )}

        {pending && (
          <ConfirmDialog
            title="Chạy thử lệnh"
            onClose={() => ask(undefined)}
            onConfirm={() => {
              const f = pending;
              ask(undefined);
              void run(async () => {
                const bindings = objectField(f.get("bindings"));
                const result = await mutate<Models["JobAccepted"]>(
                  revisionUrl(item, "test"),
                  {
                    workspaceRef: ws.id,
                    odooEnv: f.get("odooEnv"),
                    odooProfile: f.get("odooProfile"),
                    bindings,
                  },
                );
                if (result) set(result.jobId);
              });
            }}
          >
            Chạy thử {item.commandKey} trên môi trường{" "}
            {String(pending.get("odooEnv"))}?
          </ConfirmDialog>
        )}
        {job && (
          <p role="status">Đã gửi lần chạy thử {job}. Chưa có kết quả.</p>
        )}
        {error && <p role="alert">{error}</p>}
      </div>
    </Drawer>
  );
}

const key = (c: Command) =>
  JSON.stringify([c.scopeKey, c.commandKey, c.revision]);

export function CommandLibraryPage() {
  const { ws } = useWorkspace();
  const { data, error, reload } = useResource<Command[]>(
    "/commands?workspaceRef=" + encodeURIComponent(ws.id),
  );
  const [item, select] = useState<Command>(),
    [editor, edit] = useState<{ base?: Command }>(),
    [filter, set] = useState(""),
    [status, pick] = useState("");

  const rows = (data ?? []).filter(
    (c) =>
      (!status || status === c.status) &&
      [c.commandKey, c.scopeKey, ...Object.values(c.compatibility).flat()]
        .join(" ")
        .toLowerCase()
        .includes(filter.toLowerCase()),
  );

  function done(c: Command) {
    edit(undefined);
    select(c);
    void reload();
  }

  return (
    <div className="commands-workbench">
      <section className="panel commands-main">
        <div className="section-head">
          <div className="section-head-copy">
            <div className="row" style={{ gap: 8 }}>
              <h2>Thư viện lệnh</h2>
              <span className="sitemap-count">{rows.length}</span>
            </div>
            <small>
              Các lệnh Python tái sử dụng cho màn hình Odoo tùy chỉnh. Nhấn vào từng dòng để chạy thử hoặc xuất bản.
            </small>
          </div>
          <div className="row">
            <button type="button" onClick={reload}>
              <RefreshCw aria-hidden="true" />
              Làm mới
            </button>
            <button
              type="button"
              className="primary"
              onClick={() => edit({})}
            >
              <Plus aria-hidden="true" />
              Tạo lệnh
            </button>
          </div>
        </div>

        <div className="row command-filters">
          <div className="search-wrap">
            <Search aria-hidden="true" />
            <input
              type="search"
              aria-label="Tìm lệnh tùy chỉnh"
              placeholder="Mã, module, màn hình, phiên bản…"
              value={filter}
              onChange={(e) => set(e.target.value)}
            />
          </div>
          <FilterGroup count={Number(Boolean(status))} reset={() => pick("")}>
            <Select
              ariaLabel="Trạng thái"
              value={status}
              onChange={pick}
              options={[
                { value: "", label: "Mọi trạng thái" },
                { value: "draft", label: "Nháp", meta: "draft" },
                { value: "published", label: "Đã xuất bản", meta: "published" },
                { value: "retired", label: "Ngừng dùng", meta: "retired" },
              ]}
            />
          </FilterGroup>
        </div>

        {error && <p role="alert">{error}</p>}

        <DataTable
          rows={rows}
          rowKey={key}
          empty={
            <div className="inspector-empty">
              <div className="row" style={{ justifyContent: "center", marginBottom: 6 }}>
                <Terminal size={18} aria-hidden="true" />
                <strong>Chưa có lệnh phù hợp.</strong>
              </div>
              <span>
                Bấm “+ Tạo lệnh” để viết thủ công hoặc dùng khung “Ghi thao tác” bên cạnh để tạo template tự động.
              </span>
            </div>
          }
          onRowClick={select}
          columns={[
            {
              title: "Mã lệnh",
              cell: (c) => <strong>{c.commandKey}</strong>,
            },
            { title: "Phiên bản", cell: (c) => <code>@{c.revision}</code> },
            { title: "Phạm vi", cell: (c) => <code>{c.scopeKey}</code> },
            {
              title: "Trạng thái",
              cell: (c) => <StatusBadge value={c.status} />,
            },
          ]}
        />
      </section>

      <div className="commands-recorder">
        <RecorderControlBar refresh={reload} />
      </div>

      {item && (
        <RevisionDetail
          item={item}
          done={done}
          close={() => select(undefined)}
          edit={() => {
            edit({ base: item });
            select(undefined);
          }}
        />
      )}
      {editor && (
        <CommandEditor {...editor} done={done} close={() => edit(undefined)} />
      )}
    </div>
  );
}
