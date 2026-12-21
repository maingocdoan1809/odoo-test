import { useCallback, useEffect, useState } from "react";
import { Check, Loader2, TriangleAlert, X } from "lucide-react";
import { mutate } from "../../../shared/api/useResource";
import type { Models } from "../../../shared/api/types";

type Item = Models["PreflightItem"];

// Between upload and analysis: read-only checks of the environment this session will run on.
export function EnvCheck({ sessionId, onResult }: { sessionId: string; onResult: (ok: boolean) => void }) {
  const [items, setItems] = useState<Item[]>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const run = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const result = (await mutate<Item[]>("/sessions/" + encodeURIComponent(sessionId) + "/preflight")) ?? [];
      setItems(result);
      onResult(result.every((i) => i.ok || !i.required));
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e));
      onResult(false);
    } finally {
      setLoading(false);
    }
  }, [sessionId, onResult]);
  useEffect(() => {
    void run();
  }, [run]);
  const blocking = items?.filter((i) => !i.ok && i.required).length ?? 0;
  return (
    <section className="env-check" aria-label="Kiểm tra môi trường">
      <header>
        <strong>Kiểm tra môi trường</strong>
        <small>
          {loading ? "Đang kiểm tra…" : error ? "Không kiểm tra được" : blocking ? `${blocking} mục cần xử lý` : "Sẵn sàng phân tích"}
        </small>
        <button type="button" className="link-btn" disabled={loading} onClick={() => void run()}>
          Kiểm tra lại
        </button>
      </header>
      {error && <p role="alert">{error}</p>}
      <ul>
        {loading && !items && <li className="is-loading"><Loader2 size={14} className="spin" aria-hidden="true" /> Đang kết nối Odoo…</li>}
        {items?.map((i) => (
          <li key={i.id} className={i.ok ? "is-ok" : i.required ? "is-bad" : "is-warn"}>
            <span className="env-icon" aria-hidden="true">
              {i.ok ? <Check size={14} /> : i.required ? <X size={14} /> : <TriangleAlert size={14} />}
            </span>
            <span className="env-label">{i.label}</span>
            <span className="env-detail">{i.detail}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
