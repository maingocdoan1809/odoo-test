import { useEffect, useRef } from "react";
import type { SessionEvent } from "../api/types";
export function subscribe(
  id: string,
  receive: (event: SessionEvent) => void,
  reset: () => void,
  initialCursor = 0,
) {
  let cursor = initialCursor;
  let closed = false;
  // Native reconnect carries Last-Event-ID while this EventSource stays open.
  const stream = new EventSource(
    "/api/v1/sessions/" +
      encodeURIComponent(id) +
      "/events" +
      (initialCursor ? "?after=" + initialCursor : ""),
  );
  const stale = () => {
    if (closed) return;
    closed = true;
    stream.close();
    reset();
  };
  stream.addEventListener("reset", stale);
  stream.onmessage = (message) => {
    if (closed) return;
    let event: SessionEvent;
    try {
      event = JSON.parse(message.data);
    } catch {
      return stale();
    }
    if (!Number.isSafeInteger(event?.id) || !event.kind) return stale();
    if (event.id <= cursor) return;
    if (cursor && event.id !== cursor + 1) return stale();
    cursor = event.id;
    receive(event);
  };
  stream.onerror = () => {
    if (stream.readyState === EventSource.CLOSED) stale();
  };
  return () => {
    closed = true;
    stream.close();
  };
}
export function useSessionStream(
  id: string,
  receive: (event: SessionEvent) => void,
  reset: () => void,
  epoch = 0,
  initialCursor = 0,
) {
  const handlers = useRef({ receive, reset });
  useEffect(() => {
    handlers.current = { receive, reset };
  }, [receive, reset]);
  useEffect(
    () =>
      subscribe(
        id,
        (e) => handlers.current.receive(e),
        () => handlers.current.reset(),
        initialCursor,
      ),
    [id, epoch, initialCursor],
  );
}
