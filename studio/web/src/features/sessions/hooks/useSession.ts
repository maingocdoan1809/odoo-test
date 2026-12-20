import { createActivity } from "../../ai/hooks/useAiActivity";
import { useEffect, useRef, useState } from "react";
import {
  useAction,
  useResource,
  mutate,
} from "../../../shared/api/useResource";
import { useSessionStream } from "../../../shared/api/useSessionStream";
import type { Models, SessionEvent } from "../../../shared/api/types";
export type Action = (
  endpoint: string,
  body?: unknown,
  method?: string,
) => Promise<boolean>;
export function useSession(id: string) {
  const path = "/sessions/" + encodeURIComponent(id);
  const { data, error, reload } = useResource<Models["SessionDetail"]>(
    path + "?proposals=review",
  );
  const action = useAction();
  const [activity] = useState(createActivity);
  const [events, set] = useState<SessionEvent[]>([]),
    [epoch, restart] = useState(0);
  const [after, setAfter] = useState(0);
  const refresh = useRef<(cursor: number) => void>(() => {});
  const cursorRef = useRef(0);
  useEffect(() => {
    let timer: number | undefined;
    let pending = 0;
    let running = false;
    let disposed = false;
    let reset = false;
    cursorRef.current = -1;

    // Collapse bursts while a snapshot is in flight. Keep a trailing read
    // only for events newer than the returned snapshot.
    function schedule(cursor: number) {
      if (cursor < 0) reset = true;
      pending = Math.max(pending, cursor);
      if (disposed || running || timer !== undefined) return;
      if (!reset && (cursorRef.current < 0 || pending <= cursorRef.current)) return;
      timer = window.setTimeout(async () => {
        timer = undefined;
        if (!reset && pending <= cursorRef.current) return;
        running = true;
        pending = 0;
        const snapshot = await reload();
        if (disposed) return;
        running = false;
        if (snapshot)
          cursorRef.current = Math.max(cursorRef.current, snapshot.eventCursor);
        if (reset) {
          reset = false;
          setAfter(cursorRef.current);
          restart((n) => n + 1);
        }
        schedule(0);
      }, reset ? 2000 : 250);
    }
    refresh.current = schedule;
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [id, reload]);
  useEffect(() => {
    if (!data && !error) return;
    cursorRef.current = Math.max(cursorRef.current, data?.eventCursor ?? 0);
    refresh.current(0);
  }, [data, error]);
  // A reconnect can replay thousands of messages. Notify both panels once
  // per batch, preserving step history and the full AI activity log.
  const queue = useRef<SessionEvent[]>([]);
  const flush = useRef<number | undefined>(undefined);
  useEffect(() => () => clearTimeout(flush.current), []);
  useSessionStream(
    id,
    (event) => {
      queue.current.push(event);
      if (flush.current === undefined) {
        flush.current = window.setTimeout(() => {
          flush.current = undefined;
          const start = activity.snapshot().length;
          activity.push(queue.current);
          queue.current = [];
          const updates = activity.snapshot().slice(start)
            .filter((item) => !item.kind.startsWith("agent."));
          if (updates.length) set((old) => old.concat(updates));
        }, 50);
      }
      if (/^(oqa\.case|oqa\.phase|session\.|agent\.message\.final)/.test(event.kind))
        refresh.current(event.id);
    },
    () => refresh.current(-1),
    epoch,
    after,
  );
  const act: Action = (endpoint, body, method) =>
    action.run(async () => {
      await mutate(
        path + endpoint,
        body,
        method,
        /^\/(approve|analyze|resume|rerun|cases\/[^/]+\/hybrid\/prepare)$/.test(endpoint)
          ? crypto.randomUUID()
          : undefined,
      );
      await reload();
    });
  return {
    data,
    activity,
    act,
    events,
    error: action.error || error,
    busy: action.busy,
    reload,
    run: action.run,
  };
}
