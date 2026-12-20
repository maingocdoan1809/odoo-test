import { useEffect, useId, useState } from "react";
import type { Models } from "../../../shared/api/types";
import {
  mutate,
  useAction,
  useResource,
} from "../../../shared/api/useResource";
import { Modal } from "../../../shared/components";
export function AiLoginDialog({
  id,
  close,
}: {
  id: string;
  close: () => void;
}) {
  const path = "/login-attempts/" + encodeURIComponent(id);
  const [active, set] = useState(true);
  const { data, error, reload } = useResource<Models["LoginAttempt"]>(
    path,
    active ? 2000 : 0,
  );
  const action = useAction();
  const formId = useId();
  useEffect(() => {
    if (data && !["starting", "waiting"].includes(data.status)) set(false);
  }, [data]);
  const cancel = () => {
    if (active)
      void action.run(async () => {
        await mutate(path, undefined, "DELETE");
        close();
      });
    else close();
  };
  return (
    <Modal
      size="sm"
      title="Đăng nhập CLI"
      onClose={cancel}
      footer={
        <>
          {active ? (
            <button type="button" disabled={action.busy} onClick={cancel}>
              Hủy đăng nhập
            </button>
          ) : (
            <button type="button" onClick={close}>
              Đóng
            </button>
          )}
          {active && data?.pasteBack && (
            <button
              type="submit"
              form={formId}
              className="primary"
              disabled={action.busy}
            >
              Xác nhận
            </button>
          )}
        </>
      }
    >
      <div className="stack">
        <p>{data?.detail || data?.status || "Đang kết nối…"}</p>
        {active && data?.url && /^https?:\/\//i.test(data.url) && (
          <a href={data.url} target="_blank" rel="noreferrer">
            Mở trang đăng nhập
          </a>
        )}
        {active && data?.deviceCode && <pre>{data.deviceCode}</pre>}
        {active && data?.pasteBack && (
          <form
            id={formId}
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const code = new FormData(form).get("code");
              form.reset();
              void action.run(async () => {
                await mutate(path + "/complete", { code });
                await reload();
              });
            }}
          >
            <label>
              Mã xác nhận hoặc URL
              <input name="code" type="password" required autoComplete="off" />
            </label>
          </form>
        )}
        {(error || action.error) && <p role="alert">{error || action.error}</p>}
      </div>
    </Modal>
  );
}
