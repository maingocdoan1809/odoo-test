import { useId, useState } from "react";
import { Pencil, Plus } from "lucide-react";
import type { Models } from "../../shared/api/types";
import { useAction, mutate } from "../../shared/api/useResource";
import { DataTable, Modal } from "../../shared/components";
import { useWorkspace } from "./WorkspaceSettingsPage";

type Profile = Models["WorkspaceProfile"];

export function profileBody(data: FormData, envs: string[], editing: boolean) {
  const passwords = Object.fromEntries(
    envs.flatMap((env, i) => {
      const value = data.get("password" + i);
      return typeof value === "string" && value ? [[env, value]] : [];
    }),
  );
  return {
    name: editing ? undefined : String(data.get("name")),
    login: String(data.get("login")),
    language: String(data.get("language") || "") || undefined,
    passwords: Object.keys(passwords).length ? passwords : undefined,
  };
}

function ProfileModal({
  profile,
  close,
}: {
  profile?: Profile;
  close: () => void;
}) {
  const { ws, path, reload } = useWorkspace(),
    envs = Object.keys(ws.envs);
  const { run, busy, error } = useAction(),
    formId = useId();
  return (
    <Modal
      title={profile ? "Sửa tài khoản" : "Thêm tài khoản Odoo"}
      onClose={close}
      footer={
        <>
          <button type="button" onClick={close}>
            Hủy
          </button>
          <button
            type="submit"
            form={formId}
            disabled={busy}
            className="primary"
          >
            Lưu tài khoản
          </button>
        </>
      }
    >
      <form
        id={formId}
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const body = profileBody(new FormData(form), envs, !!profile);
          form
            .querySelectorAll<HTMLInputElement>("input[type=password]")
            .forEach((input) => (input.value = ""));
          void run(async () => {
            await mutate(
              path +
                "/profiles" +
                (profile ? "/" + encodeURIComponent(profile.name) : ""),
              body,
              profile ? "PATCH" : "POST",
            );
            await reload();
            close();
          });
        }}
      >
        <label>
          Tên profile
          <input
            name="name"
            readOnly={!!profile}
            required
            defaultValue={profile?.name}
          />
        </label>
        <label>
          Đăng nhập
          <input name="login" required defaultValue={profile?.login} />
        </label>
        <label>
          Ngôn ngữ
          <input
            name="language"
            placeholder="vi_VN"
            defaultValue={profile?.language ?? ""}
          />
        </label>
        {envs.map((env, i) => (
          <label key={env}>
            Mật khẩu · {env}
            <input
              name={"password" + i}
              type="password"
              autoComplete="new-password"
              placeholder={profile ? "Để trống để giữ nguyên" : ""}
            />
          </label>
        ))}
        {error && (
          <p role="alert">
            Không lưu được tài khoản. Kiểm tra cấu hình và nhập lại mật khẩu.
          </p>
        )}
      </form>
    </Modal>
  );
}

export function OdooProfiles() {
  const { ws } = useWorkspace(),
    [form, set] = useState<{ profile?: Profile }>();
  return (
    <section className="panel stack">
      <div className="section-head">
        <div className="section-head-copy">
          <h2>Tài khoản Odoo</h2>
          <small>
            Mỗi profile gắn với một tài khoản đăng nhập và mật khẩu theo từng môi trường.
          </small>
        </div>
        <button className="primary" onClick={() => set({})}>
          <Plus aria-hidden="true" />
          Thêm tài khoản
        </button>
      </div>
      <DataTable
        rows={ws.profiles}
        rowKey={(p) => p.name}
        columns={[
          { title: "Profile", cell: (p) => <strong>{p.name}</strong> },
          { title: "Đăng nhập", cell: (p) => <code>{p.login}</code> },
          { title: "Ngôn ngữ", cell: (p) => p.language || "—" },
          {
            title: "Đã lưu mật khẩu",
            cell: (p) =>
              p.credentialEnvs?.length ? (
                <div className="row" style={{ gap: 4 }}>
                  {p.credentialEnvs.map((e) => (
                    <span key={e} className="sitemap-tag">
                      {e}
                    </span>
                  ))}
                </div>
              ) : (
                "—"
              ),
          },
          {
            title: "Thao tác",
            cell: (p) => (
              <button onClick={() => set({ profile: p })}>
                <Pencil aria-hidden="true" />
                Sửa
              </button>
            ),
          },
        ]}
      />
      {form && <ProfileModal {...form} close={() => set(undefined)} />}
    </section>
  );
}
