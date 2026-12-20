import { useState, useCallback, useEffect, useRef } from "react";
import { request, isRevisionConflict } from "./httpClient";
export function useResource<T>(path: string, interval = 0) {
  const [data, set] = useState<T>(),
    [error, fail] = useState("");
  const serial = useRef(0);
  const reload = useCallback(async () => {
    const n = ++serial.current;
    try {
      const value = await request<T>(path);
      if (n === serial.current) {
        set(value);
        fail("");
      }
      return value;
    } catch (e) {
      if (n === serial.current) fail(String(e));
    }
  }, [path]);
  useEffect(() => {
    set(undefined);
    void reload();
    const timer = interval ? setInterval(reload, interval) : undefined;
    return () => {
      serial.current++;
      clearInterval(timer);
    };
  }, [reload, interval]);
  return { data, error, reload };
}
export function mutate<T>(
  path: string,
  body?: unknown,
  method = "POST",
  idempotencyKey?: string,
) {
  return request<T>(path, {
    method,
    body: JSON.stringify(body),
    idempotencyKey,
  });
}
export function useAction() {
  const [busy, set] = useState(false),
    [error, fail] = useState(""),
    lock = useRef(false);
  async function run(fn: () => Promise<unknown>) {
    if (lock.current) return false;
    lock.current = true;
    set(true);
    fail("");
    try {
      await fn();
      return true;
    } catch (e) {
      fail(
        isRevisionConflict(e)
          ? "Phiên vừa thay đổi. Hãy sao chép nội dung đang sửa và tải lại phiên."
          : String(e),
      );
      return false;
    } finally {
      set(false);
      lock.current = false;
    }
  }
  return { run, busy, error };
}
