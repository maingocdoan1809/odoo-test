import { Link } from "react-router-dom";
import { useId, useState } from "react";
import { BookOpen, CircleDot, Code2, Plus, Pencil } from "lucide-react";
import type { Screen } from "./graph";
import { Drawer, StatusBadge } from "../../shared/components";
import type { Models } from "../../shared/api/types";
import { mutate, useResource, useAction } from "../../shared/api/useResource";
import { useWorkspace } from "../workspaces/WorkspaceSettingsPage";

type Rule = Models["ScreenRule"];

function ScreenRuleEditor({
  formId,
  rule,
  screenRef,
  onBusyChange,
  finish,
}: {
  formId: string;
  rule?: Rule;
  screenRef: string;
  onBusyChange: (busy: boolean) => void;
  finish: () => void;
}) {
  const { path } = useWorkspace();
  const { error, run } = useAction();
  return (
    <form
      id={formId}
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        const body = {
          text: String(f.get("text")),
          sourceRefs: String(f.get("refs"))
            .split("\n")
            .map((v) => v.trim())
            .filter(Boolean),
        };
        onBusyChange(true);
        void run(async () => {
          try {
            if (rule)
              await mutate(
                path + "/screen-rules/" + encodeURIComponent(rule.id),
                { ...body, baseRevision: rule.revision },
                "PATCH",
              );
            else await mutate(path + "/screen-rules", { ...body, screenRef });
            finish();
          } finally {
            onBusyChange(false);
          }
        });
      }}
    >
      <label>
        Quy tắc nghiệp vụ
        <textarea
          required
          name="text"
          defaultValue={rule?.text}
          placeholder="Ví dụ: Chỉ xác nhận báo giá khi có ít nhất 1 dòng sản phẩm…"
          rows={5}
        />
      </label>
      <label>
        Nguồn BD (mỗi dòng một tham chiếu)
        <textarea
          name="refs"
          rows={3}
          placeholder="BD-SALE-07 · Mục 2.3"
          defaultValue={rule?.sourceRefs?.join("\n")}
        />
      </label>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}

export function ScreenInspectorDrawer({
  screen,
  close,
}: {
  screen: Pick<Screen, "ref" | "title" | "model" | "menu" | "raw"> &
    Partial<Pick<Screen, "app" | "viewModes">>;
  close: () => void;
}) {
  const { ws, path } = useWorkspace();
  const { data, error, reload } = useResource<Rule[]>(
    path + "/screen-rules?screenRef=" + encodeURIComponent(screen.ref),
  );
  const [editor, set] = useState<{ rule?: Rule }>();
  const [busy, setBusy] = useState(false);
  const formId = useId();
  const viewModes = screen.viewModes ?? [];
  const appLabel =
    screen.app ||
    screen.menu.split(/\s*(?:\/|›|>)\s*/)[0]?.trim() ||
    "Action nội bộ";

  return (
    <Drawer
      title={screen.title}
      onClose={close}
      footer={
        editor ? (
          <>
            <button type="button" onClick={() => set(undefined)}>
              Hủy
            </button>
            <button
              type="submit"
              form={formId}
              className="primary"
              disabled={busy}
            >
              {busy ? "Đang lưu…" : "Lưu quy tắc"}
            </button>
          </>
        ) : (
          <>
            <Link
              className="drawer-action-link"
              to={
                "/workspaces/" +
                ws.id +
                "/commands?screen=" +
                encodeURIComponent(screen.ref)
              }
            >
              <CircleDot aria-hidden="true" />
              Ghi thao tác trên màn hình này
            </Link>
            <button type="button" onClick={close}>
              Đóng
            </button>
          </>
        )
      }
    >
      <div className="stack">
        <section className="inspector-card">
          <div className="inspector-meta-row">
            <span className="inspector-label">Phân hệ</span>
            <strong>{appLabel}</strong>
          </div>
          <div className="inspector-meta-row">
            <span className="inspector-label">Đường dẫn menu</span>
            <span>{screen.menu || "Action không gắn menu"}</span>
          </div>
          <div className="inspector-meta-row">
            <span className="inspector-label">Model</span>
            <code>{screen.model || "—"}</code>
          </div>
          <div className="inspector-meta-row">
            <span className="inspector-label">XML ID</span>
            <code>{screen.ref}</code>
          </div>
          {viewModes.length > 0 && (
            <div className="inspector-meta-row">
              <span className="inspector-label">Chế độ xem</span>
              <div className="sitemap-node-tags">
                {viewModes.map((m) => (
                  <span key={m} className="sitemap-tag">
                    {m}
                  </span>
                ))}
              </div>
            </div>
          )}
        </section>

        <details className="inspector-tech">
          <summary>
            <Code2 aria-hidden="true" />
            Thông tin kỹ thuật (JSON)
          </summary>
          <pre>{JSON.stringify(screen.raw, null, 2)}</pre>
        </details>

        <section className="inspector-rules">
          <div className="inspector-rules-head">
            <div className="row">
              <BookOpen className="inspector-head-icon" aria-hidden="true" />
              <h3>Quy tắc BD</h3>
              {data && <span className="sitemap-count">{data.length}</span>}
            </div>
            {!editor && (
              <button
                type="button"
                className="primary"
                onClick={() => set({})}
              >
                <Plus aria-hidden="true" />
                Thêm quy tắc
              </button>
            )}
          </div>

          {error && <p role="alert">{error}</p>}

          {editor ? (
            <div className="inspector-editor-card">
              <ScreenRuleEditor
                formId={formId}
                rule={editor.rule}
                screenRef={screen.ref}
                onBusyChange={setBusy}
                finish={() => {
                  set(undefined);
                  void reload();
                }}
              />
            </div>
          ) : data?.length ? (
            <div className="stack">
              {data.map((r) => (
                <article key={r.id} className="rule-card">
                  <div className="rule-card-head">
                    <div className="row">
                      <span className="badge">v{r.revision}</span>
                      <StatusBadge value={r.status} />
                    </div>
                    <button
                      type="button"
                      className="rule-edit-btn"
                      onClick={() => set({ rule: r })}
                    >
                      <Pencil aria-hidden="true" />
                      Sửa
                    </button>
                  </div>
                  <p className="rule-card-text">{r.text}</p>
                  {r.sourceRefs && r.sourceRefs.length > 0 && (
                    <div className="sitemap-node-tags">
                      {r.sourceRefs.map((ref) => (
                        <span key={ref} className="sitemap-tag">
                          {ref}
                        </span>
                      ))}
                    </div>
                  )}
                </article>
              ))}
            </div>
          ) : (
            <div className="inspector-empty">
              Chưa có quy tắc BD riêng cho màn hình này. Thêm quy tắc để AI tự
              đối chiếu khi phân tích testcase.
            </div>
          )}
        </section>
      </div>
    </Drawer>
  );
}
