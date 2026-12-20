"""Record semantic controls from a dedicated, signed-in Odoo browser."""

import asyncio
from pathlib import Path
import re
from threading import Event
from urllib.parse import urlsplit
from uuid import uuid4

from oqa import OqaError
from oqa.run.case import Live

from .persistence.repositories import utc_ms


CAPTURE = r"""
(() => {
  if (window.oqaRecorderActive) return;
  window.oqaRecorderActive = true;
  for (const type of ["click", "change", "keydown"]) document.addEventListener(type, event => {
    if (!event.isTrusted || !(event.target instanceof Element)) return;
    if (type === "keydown" && !(event.altKey && event.shiftKey && event.code === "KeyV")) return;
    const target = event.target.closest("[data-menu-xmlid], [name], [aria-label], input, textarea");
    if (!target || target.closest("form[action*='login']")) return;
    if (target.matches("input[type=password], input[type=hidden], input[type=file]")) return;
    const menu = target.getAttribute("data-menu-xmlid");
    const field = target.getAttribute("name");
    const label = target.getAttribute("aria-label");
    if (!menu && !field && !label) return;
    window.studioCapture({kind: type === "keydown" ? "verify" : type, menu, field, label, role: target.getAttribute("role")});
  }, true);
})();
"""

_SENSITIVE = re.compile(r"password|secret|token|authorization|api.?key|session.?id|csrf|credential", re.I)
_IDENTIFIER = re.compile(r"[a-zA-Z][a-zA-Z0-9_.-]{0,119}\Z")


def _origin(url: str) -> tuple:
    parsed = urlsplit(url)
    return parsed.scheme, parsed.hostname, parsed.port or {"https": 443, "http": 80}.get(parsed.scheme)


def semantic_event(value: dict) -> dict | None:
    if not isinstance(value, dict) or value.get("kind") not in {"click", "change", "verify"}:
        return None
    raw = {key: field.strip() for key in ("menu", "field", "label", "role")
           if isinstance(field := value.get(key), str) and 0 < len(field.strip()) <= 120}
    if any(_SENSITIVE.search(field) for field in raw.values()):
        return None
    fields = {key: text for key, text in raw.items()
              if _IDENTIFIER.fullmatch(text) or (key == "label" and "@" not in text and not any(c in text for c in "\r\n"))}
    if not {"menu", "field", "label"} & fields.keys():
        return None
    return {"kind": value["kind"], **fields}


class Recorder:
    def __init__(self, repo, root: Path, *, browser=Live):
        self.repo = repo
        self.root = root
        self.browser = browser
        self.active = {}

    async def start(self, payload, url, artifact_writer):
        if self.active:
            raise OqaError("A recording is already open")
        target = _origin(url)
        row = self.repo.create(**payload.model_dump(), status="recording", authored_by="studio-user")
        record_id = row["id"]
        stop = Event()
        loop = asyncio.get_running_loop()
        ready = loop.create_future()

        def notify(error=None):
            if ready.done():
                return
            if error:
                ready.set_exception(error)
            else:
                ready.set_result(None)

        def record():
            events = []
            live = None
            try:
                live = self.browser(row["workspace_ref"], row["odoo_env"], row["odoo_profile"],
                                    self.root / "recordings" / record_id, headless=False)
                if row["screen_ref"]:
                    live.o.open(row["screen_ref"])
                page = live.page

                def capture(source, payload):
                    if (source["frame"] == page.main_frame and _origin(page.url) == target and len(events) < 2000
                            and (item := semantic_event(payload)) and (not events or events[-1] != item)):
                        events.append(item)

                page.expose_binding("studioCapture", capture)
                page.add_init_script(CAPTURE)
                page.evaluate(CAPTURE)
                loop.call_soon_threadsafe(notify)
                for _ in range(7200):
                    if stop.is_set() or page.is_closed():
                        break
                    page.wait_for_timeout(250)
                artifact_id = artifact_writer({"events": events})
                self.repo.update(record_id, status="stopped", artifact_id=artifact_id, stopped_at=utc_ms())
            except OqaError as err:
                self.repo.update(record_id, status="failed", stopped_at=utc_ms())
                loop.call_soon_threadsafe(notify, err)
            except Exception:
                self.repo.update(record_id, status="failed", stopped_at=utc_ms())
                loop.call_soon_threadsafe(notify, OqaError("Could not open or record the Odoo browser"))
            finally:
                if live:
                    live.close()

        task = asyncio.create_task(asyncio.to_thread(record))
        self.active[record_id] = stop, task
        task.add_done_callback(lambda _: self.active.pop(record_id, None))
        try:
            await asyncio.wait_for(asyncio.shield(ready), 60)
        except (TimeoutError, asyncio.CancelledError):
            stop.set()
            ready.cancel()
            raise
        return self.repo.get(record_id)

    async def stop(self, id):
        row = self.repo.get(id)
        if row is None:
            return None
        if current := self.active.get(id):
            signal, task = current
            signal.set()
            await asyncio.shield(task)
        elif row["status"] == "recording":
            self.repo.update(id, status="failed", stopped_at=utc_ms())
        return self.repo.get(id)

    async def close(self):
        await asyncio.gather(*(self.stop(id) for id in tuple(self.active)), return_exceptions=True)
