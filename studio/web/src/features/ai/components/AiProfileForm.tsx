import { useId } from "react";
import type { Models } from "../../../shared/api/types";
type Profile = Models["AiProfile"];
import { Modal, Select } from "../../../shared/components";
import { mutate, useAction } from "../../../shared/api/useResource";
export function AiProfileForm({
  profile,
  close,
}: {
  profile?: Profile;
  close: () => void;
}) {
  const action = useAction();
  const formId = useId();
  return (
    <Modal
      title={profile ? "Sửa profile" : "Thêm profile AI"}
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
            disabled={action.busy}
          >
            Lưu profile
          </button>
        </>
      }
    >
      <form
        id={formId}
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          const values = Object.fromEntries(
            [...new FormData(e.currentTarget)]
              .map(([k, v]) => [k, String(v).trim()])
              .filter(([, v]) => v.length > 0),
          );
          void action.run(async () => {
            await mutate(
              profile ? "/ai-profiles/" + profile.id : "/ai-profiles",
              values,
              profile ? "PATCH" : "POST",
            );
            close();
          });
        }}
      >
        <label>
          CLI
          <Select
            disabled={!!profile}
            name="provider"
            required
            defaultValue={profile?.provider ?? "codex"}
            options={[
              { value: "codex", label: "Codex", meta: "app-server" },
              { value: "claude", label: "Claude", meta: "stream-json" },
              { value: "agy", label: "Agy", meta: "ACP" },
            ]}
          />
        </label>
        {(
          [
            ["name", "Tên profile", "Ví dụ: Codex chính"],
            ["executable", "Đường dẫn CLI (tùy chọn)", "Tự động dò CLI đã cài trên máy"],
            ["configScope", "Thư mục cấu hình (tùy chọn)", "Mặc định theo hệ thống"],
            ["model", "Model", "Mặc định của CLI"],
            ["effort", "Mức suy luận", "Mặc định của CLI"],
          ] as const
        ).map(([k, label, hint]) => (
          <label key={k}>
            {label}
            <input
              required={k === "name"}
              name={k}
              placeholder={hint}
              defaultValue={profile?.[k] ?? ""}
            />
          </label>
        ))}
        <label>
          Quyền
          <Select
            name="policy"
            required
            defaultValue={profile?.policy ?? "ask"}
            options={[
              { value: "ask", label: "Hỏi trước" },
              { value: "auto", label: "Tự động" },
              { value: "readOnly", label: "Chỉ đọc" },
            ]}
          />
        </label>
        {action.error && <p role="alert">{action.error}</p>}
      </form>
    </Modal>
  );
}
