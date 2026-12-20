import { useSyncExternalStore } from "react";
import type { SessionEvent } from "../../../shared/api/types";
export function appendEvents(old: SessionEvent[], batch: SessionEvent[]) {
  let last = old.at(-1)?.id ?? 0;
  const fresh = batch.filter((event) => {
    if (event.id <= last) return false;
    last = event.id;
    return true;
  });
  return fresh.length ? old.concat(fresh) : old;
}
export function createActivity() {
  let events: SessionEvent[] = [];
  const listeners = new Set<() => void>();
  return {
    subscribe(fn: () => void) {
      listeners.add(fn);
      return () => {
        listeners.delete(fn);
      };
    },
    snapshot: () => events,
    push(event: SessionEvent | SessionEvent[]) {
      const next = appendEvents(events, Array.isArray(event) ? event : [event]);
      if (next === events) return;
      events = next;
      listeners.forEach((fn) => fn());
    },
  };
}
export function useAiActivity(store: ReturnType<typeof createActivity>) {
  return useSyncExternalStore(store.subscribe, store.snapshot);
}
