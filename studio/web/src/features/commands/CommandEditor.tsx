import { useId } from "react";
import { Modal } from "../../shared/components";
import { useWorkspace } from "../workspaces/WorkspaceSettingsPage";
import { useAction, mutate } from "../../shared/api/useResource";
import { type Command, compatibility, objectField, values } from "./commands";
export function CommandEditor({
  base,
  close,
  done,
}: {
  base?: Command;
  close: () => void;
  done: (c: Command) => void;
}) {
  const { ws } = useWorkspace(),
    { run, error, busy } = useAction(),
    formId = useId();
  return (
    <Modal
      size="lg"
      title={base ? "Phiên bản mới · " + base.commandKey : "Tạo lệnh"}
      onClose={close}
      footer={
        <>
          <button type="button" onClick={close}>
            Hủy
          </button>
          <button
            type="submit"
            form={formId}
            className="primary"
            disabled={busy}
          >
            Lưu bản nháp
          </button>
        </>
      }
    >
      <form
        id={formId}
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          void run(async () => {
            const body = {
              scopeKey: String(f.get("scopeKey")),
              source: String(f.get("source")),
              sourceRefs: values(f.get("refs")),
              parameters: objectField(f.get("parameters")),
              compatibility: compatibility(f),
            };
            const result = base
              ? await mutate<Command>(
                  "/commands/" +
                    encodeURIComponent(base.commandKey) +
                    "/revisions",
                  body,
                )
              : await mutate<Command>("/commands", {
                  ...body,
                  commandKey: f.get("commandKey"),
                });
            if (result) done(result);
          });
        }}
      >
        {!base && (
          <label>
            Mã lệnh
            <input required name="commandKey" />
          </label>
        )}
        <label>
          Phạm vi
          <input
            name="scopeKey"
            required
            defaultValue={base?.scopeKey ?? ws.id}
            readOnly={!!base}
          />
        </label>
        <label>
          Mã nguồn Python
          <textarea name="source" rows={8} required spellCheck={false} />
        </label>
        <label>
          Tham số JSON
          <textarea
            name="parameters"
            defaultValue={JSON.stringify(base?.parameters ?? {}, null, 2)}
          />
        </label>
        <small>Phân tách các giá trị bằng dấu phẩy.</small>
        {(
          [
            "workspaceRefs",
            "odooMajorVersions",
            "editions",
            "modules",
            "screenRefs",
          ] as const
        ).map((key, i) => (
          <label key={key}>
            {
              ["Workspace", "Phiên bản Odoo", "Edition", "Module", "Màn hình"][
                i
              ]
            }
            <input
              name={key}
              defaultValue={
                base?.compatibility[key]?.join(", ") ??
                (key === "workspaceRefs" ? ws.id : "")
              }
            />
          </label>
        ))}
        <label>
          Nguồn tham chiếu
          <input name="refs" />
        </label>
        {error && <p role="alert">{error}</p>}
      </form>
    </Modal>
  );
}
