import { ConfirmButton } from "../../shared/components/ConfirmButton";
import { useId, useState } from "react";
import { Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useWorkspace } from "./WorkspaceSettingsPage";
import { useResource, useAction, mutate } from "../../shared/api/useResource";
import type { Models } from "../../shared/api/types";
import { DataTable, Modal, StatusBadge } from "../../shared/components";

type Entry = Models["KnowledgeEntry"];

export function KnowledgeTable() {
  const url = useWorkspace().path + "/knowledge";
  const { data, error, reload } = useResource<Entry[]>(url),
    action = useAction();
  const [form, set] = useState<{ entry?: Entry }>(),
    [q, search] = useState(""),
    formId = useId();

  const filtered = (data ?? []).filter((v) =>
    [v.text, v.model, v.screen]
      .join(" ")
      .toLowerCase()
      .includes(q.toLowerCase()),
  );

  return (
    <section className="panel stack">
      <div className="section-head">
        <div className="section-head-copy">
          <h2>Kiến thức dự án</h2>
          <small>
            Lưu các quy ước, trường đặc thù và bài học rút ra để AI tự động áp dụng ở các lần chạy sau.
          </small>
        </div>
        <button className="primary" onClick={() => set({})}>
          <Plus aria-hidden="true" />
          Thêm ghi chú
        </button>
      </div>

      <div className="row">
        <div className="search-wrap">
          <Search aria-hidden="true" />
          <input
            type="search"
            aria-label="Tìm kiến thức"
            placeholder="Tìm kiến thức theo nội dung, model, màn hình…"
            value={q}
            onChange={(e) => search(e.target.value)}
          />
        </div>
      </div>

      {(error || action.error) && <p role="alert">{error || action.error}</p>}

      <DataTable
        rows={filtered}
        rowKey={(v) => String(v.id)}
        empty={
          <div className="inspector-empty">
            Chưa có ghi chú kiến thức nào phù hợp.
          </div>
        }
        columns={[
          { title: "Nội dung", cell: (v) => v.text },
          {
            title: "Phạm vi",
            cell: (v) => (
              <code>
                {[v.scope, v.model, v.screen].filter(Boolean).join(" · ") || "—"}
              </code>
            ),
          },
          {
            title: "Trạng thái",
            cell: (v) => <StatusBadge value={v.status || "active"} />,
          },
          {
            title: "Thao tác",
            cell: (v) => (
              <div className="row" style={{ gap: 6 }}>
                <button onClick={() => set({ entry: v })}>
                  <Pencil aria-hidden="true" />
                  Sửa
                </button>
                <ConfirmButton
                  disabled={action.busy}
                  className="btn-danger"
                  message={"Xóa ghi chú này?"}
                  onConfirm={() =>
                    action.run(async () => {
                      await mutate(
                        url + "/" + encodeURIComponent(v.id),
                        undefined,
                        "DELETE",
                      );
                      await reload();
                    })
                  }
                >
                  <Trash2 aria-hidden="true" />
                  Xóa
                </ConfirmButton>
              </div>
            ),
          },
        ]}
      />

      {form && (
        <Modal
          title="Kiến thức dự án"
          onClose={() => set(undefined)}
          footer={
            <>
              <button type="button" onClick={() => set(undefined)}>
                Hủy
              </button>
              <button
                type="submit"
                form={formId}
                className="primary"
                disabled={action.busy}
              >
                Lưu ghi chú
              </button>
            </>
          }
        >
          <form
            id={formId}
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              const body = Object.fromEntries(new FormData(e.currentTarget));
              void action.run(async () => {
                await mutate(
                  url +
                    (form.entry ? "/" + encodeURIComponent(form.entry.id) : ""),
                  body,
                  form.entry ? "PATCH" : "POST",
                );
                await reload();
                set(undefined);
              });
            }}
          >
            <label>
              Nội dung
              <textarea
                name="text"
                rows={4}
                required
                defaultValue={form.entry?.text}
              />
            </label>
            {(["scope", "screen", "model"] as const).map((k, i) => (
              <label key={k}>
                {["Phạm vi", "Màn hình", "Model"][i]}
                <input
                  name={k}
                  defaultValue={
                    form.entry?.[k] ?? (k === "scope" ? "workspace" : "")
                  }
                />
              </label>
            ))}
            {action.error && <p role="alert">{action.error}</p>}
          </form>
        </Modal>
      )}
    </section>
  );
}
