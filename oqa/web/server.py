"""Dashboard server: JSON API over the SQLite store + one HTML page. Local only (127.0.0.1)."""
import json
import mimetypes
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import OqaError, analyze, flow, paths, store, workspace
from ..odoo import meta, sitemap
from ..run import regress

HERE = Path(__file__).parent


def state(sid):
    sess = store.session(sid)
    if not sess:
        raise OqaError(f"No session {sid}")
    cases = store.cases(sid)
    counts = {}
    for c in cases:
        k = c["verdict"] or c["status"]
        counts[k] = counts.get(k, 0) + 1
    return {"session": sess, "cases": cases, "counts": counts, "sha": analyze.strategy_hash(sid),
            "blockers": analyze.ready_to_confirm(sid) if sess["phase"] == "REVIEW" else [],
            "events": store.events(sid)[-80:]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _q(self):
        return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}

    def do_GET(self):
        route = urllib.parse.urlparse(self.path).path
        q = self._q()
        try:
            if route in ("/", "/index.html"):
                return self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
            if route == "/api/sessions":
                return self._send(200, store.sessions(q.get("ws")))
            if route == "/api/state":
                return self._send(200, state(q["session"]))
            if route == "/api/workspaces":
                return self._send(200, [{**workspace.load(w)} for w in workspace.names()])
            if route == "/api/image":
                p = Path(q["path"]).resolve()
                if not str(p).startswith(str(paths.home().resolve())) or not p.is_file():
                    return self._send(404, {"error": "not found"})
                return self._send(200, p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream")
            if route == "/api/file":
                p = Path(q["path"]).resolve()
                if not str(p).startswith(str(paths.home().resolve())) or not p.is_file():
                    return self._send(404, {"error": "not found"})
                return self._send(200, p.read_bytes(), "text/plain; charset=utf-8")
            if route == "/api/scripts":
                ws = q["ws"]
                return self._send(200, {"scripts": regress.scripts(ws), "results": store.regressions(ws)})
            if route == "/api/knowledge":
                return self._send(200, store.knowledge(q["ws"]))
            if route == "/api/screens":
                data = sitemap.load(q["ws"], q.get("profile", "admin")) or {"actions": []}
                return self._send(200, sitemap.find(data, q.get("q", ""), limit=None))
            if route == "/api/screen":
                ws, profile, xmlid = q["ws"], q.get("profile", "admin"), q["xmlid"]
                data = sitemap.load(ws, profile) or {}
                action = next((a for a in data.get("actions", []) if a["xmlid"] == xmlid), None)
                if action is None:
                    return self._send(404, {"error": "Không tìm thấy action trong sitemap của workspace."})
                screen = data.get("screens", {}).get(xmlid)
                if screen is None:
                    screen = meta.screen(flow._rpc(workspace.load(ws), "main", profile), xmlid,
                                         include_model_fields_on_error=True)
                return self._send(200, {**screen, "menu": action["menu"], "view_mode": action["view_mode"]})
            return self._send(404, {"error": "unknown route"})
        except (OqaError, KeyError) as e:
            return self._send(400, {"error": str(e)})

    def do_POST(self):
        route = urllib.parse.urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        try:
            sid = body.get("session")
            if route == "/api/select":
                store.select_review_cases(sid, body["cases"])
                return self._send(200, {"ok": True})
            if route == "/api/review":
                store.update_review_case(sid, body["case"], analysis=body.get("analysis"),
                                         decision=body.get("decision"), skip=body.get("skip"), answers=body.get("answers"))
                return self._send(200, {"ok": True})
            if route == "/api/confirm":
                analyze.confirm(sid, body["sha"])
                threading.Thread(target=flow.run_session, args=(sid,), daemon=True).start()
                return self._send(200, {"ok": True})
            if route == "/api/stop":
                flow.stop(sid)
                return self._send(200, {"ok": True})
            if route == "/api/resume":
                threading.Thread(target=flow.run_session, args=(sid,), daemon=True).start()
                return self._send(200, {"ok": True})
            if route == "/api/rerun":
                store.update_case(sid, body["case"], status="QUEUED", verdict=None)
                if store.session(sid)["phase"] in ("DONE", "REPORT", "STOPPED"):
                    threading.Thread(target=flow.run_session, args=(sid,), daemon=True).start()
                return self._send(200, {"ok": True})
            if route == "/api/workspace":
                ws = body["name"]
                data = workspace.save(ws, body["data"])
                for key, pw in (body.get("passwords") or {}).items():
                    if pw:
                        workspace.set_secret(f"{ws}/{key}", pw)
                return self._send(200, data)
            if route == "/api/knowledge":
                if body.get("delete"):
                    store.delete_knowledge(body["id"])
                elif body.get("id"):
                    store.set_knowledge(body["id"], **{k: body[k] for k in ("text", "status", "model", "screen", "scope") if k in body})
                else:
                    store.add_knowledge(body["ws"], body["text"], model=body.get("model", ""), screen=body.get("screen", ""), status="approved")
                return self._send(200, {"ok": True})
            if route == "/api/regress":
                threading.Thread(target=regress.run, args=(body["ws"], body.get("env", "main"), int(body.get("jobs", 4))), daemon=True).start()
                return self._send(200, {"ok": True})
            if route == "/api/report":
                from .. import report
                return self._send(200, {"path": str(report.write(sid))})
            return self._send(404, {"error": "unknown route"})
        except (OqaError, KeyError) as e:
            return self._send(400, {"error": str(e)})


def serve(port=8765, open_browser=True):
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if open_browser:
        open_url(url)
    return srv, url


def open_url(url):
    """Windows browser from WSL, default browser elsewhere."""
    import os
    import shutil
    import subprocess
    import webbrowser
    if "microsoft" in (Path("/proc/version").read_text().lower() if Path("/proc/version").exists() else "") and shutil.which("cmd.exe"):
        subprocess.Popen(["cmd.exe", "/c", "start", "", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif not os.environ.get("OQA_NO_BROWSER"):
        webbrowser.open(url)
