import { useState } from "react";
import { Plus } from "lucide-react";
import type { Models } from "../../../shared/api/types";
import { useResource } from "../../../shared/api/useResource";
import { AiProfileForm } from "../components/AiProfileForm";
import { AiLoginDialog } from "../components/AiLoginDialog";
import { AiProfileCard } from "../components/AiProfileCard";

type Profile = Models["AiProfile"];

export function AiSettingsPage() {
  const { data, error, reload } = useResource<Profile[]>("/ai-profiles");
  const [notice, notify] = useState("");
  const [form, edit] = useState<{ profile?: Profile }>(),
    [attempt, login] = useState("");

  return (
    <div className="stack">
      <div className="page-head">
        <div className="page-head-copy">
          <h1>Tài khoản AI</h1>
          <p className="page-sub">
            Tự động nhận diện Agy, Claude Code và Codex CLI trên máy. Kiểm tra trạng thái đăng nhập, model và hạn mức sử dụng.
          </p>
        </div>
        <button className="primary" onClick={() => edit({})}>
          <Plus aria-hidden="true" />
          Thêm profile
        </button>
      </div>

      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}

      {!data && !error ? (
        <div className="panel">Đang kiểm tra các AI CLI trên máy…</div>
      ) : (
        <div className="ai-grid">
          {data?.map((p) => (
            <AiProfileCard
              key={p.id + p.probe?.checkedAt}
              p={p}
              reload={reload}
              notify={notify}
              edit={() => edit({ profile: p })}
              login={login}
            />
          ))}
        </div>
      )}

      {form && (
        <AiProfileForm
          {...form}
          close={() => {
            edit(undefined);
            void reload();
          }}
        />
      )}
      {attempt && (
        <AiLoginDialog
          id={attempt}
          close={() => {
            login("");
            void reload();
          }}
        />
      )}
    </div>
  );
}
