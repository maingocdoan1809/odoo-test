"""Dashboard server: JSON API over the SQLite store + one HTML page. Local only (127.0.0.1)."""
import json
import mimetypes
import sqlite3
import threading
import urllib.parse
from collections import Counter, defaultdict, deque
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from select import select
from time import time

from .. import OqaError, analyze, paths, replay, store, workspace
from ..run import batch
from ..odoo import catalog, sitemap
from ..run import regress

HERE = Path(__file__).parent


def _run_timing(session, events, cases):
    elapsed, since, started = 0, None, False
    for event in events:
        if event["kind"] != "phase":
            continue
        phase = event["data"].get("phase")
        if phase in ("RUN", "REPORT") and since is None:
            since, started = event["at"], True
        elif phase in ("STOPPED", "DONE") and since is not None:
            elapsed += max(0, event["at"] - since)
            since = None
    active = session["phase"] in ("RUN", "REPORT")
    if not started:
        starts = [case["started"] for case in cases if case.get("started") is not None]
        if not starts:
            return None
        since = min(starts)
    if since is not None:
        ended = time() if active else next((e["at"] for e in reversed(events)
                                            if e["kind"] == "phase" and e["data"].get("phase") == session["phase"]), None)
        if ended is None:
            ended = max((case.get("finished") or since for case in cases), default=since)
        elapsed += max(0, ended - since)
    return {"seconds": elapsed, "active": active}


def _stages(session, events, timing):
    """Seconds spent per stage: analysis (session created until the plan was ready), review (ready until the user confirmed),
    run (the existing run clock) and the whole. A stage still in progress runs to now and is named in `current`."""
    now, created = time(), session.get("created")
    if not created:
        return None
    ready = [e["at"] for e in events if e["kind"] == "ready_for_review"]
    confirmed = next((e["at"] for e in events if e["kind"] == "confirmed"), None)
    ready_at = max((t for t in ready if confirmed is None or t <= confirmed), default=None)
    end = next((e["at"] for e in reversed(events) if e["kind"] == "phase" and e["data"].get("phase") in ("DONE", "STOPPED")), None)
    over = session["phase"] in ("DONE", "STOPPED") and end is not None
    current = None if over else ("run" if confirmed else "review" if ready_at else "analysis")
    return {"analysis": (ready_at or now) - created if (ready_at or current == "analysis") else None,
            "review": ((confirmed or now) - ready_at) if ready_at and (confirmed or current == "review") else None,
            "run": timing["seconds"] if timing else None,
            "total": (end if over else now) - created, "current": current}


_ENV_CACHE = {}


def env_gate(sid, ttl=10):
    """Readiness view for the dashboard, cached: the PgAdmin probe is a network call and the state is polled often."""
    from .. import store as st
    from ..run import readiness
    now = time()
    hit = _ENV_CACHE.get(sid)
    stamp = st.events(sid)[-1]["rowid"] if st.events(sid) else 0
    if hit and now - hit[0] < ttl and hit[1] == stamp:
        return hit[2]
    try:
        value = readiness.view(sid)
    except OqaError as err:            # a session whose workspace is gone still opens; the gate says why it cannot run
        value = {"items": [{"id": "workspace", "kind": "workspace", "status": "missing", "cases": [], "waived": False,
                            "detail": str(err), "fix": "create the workspace again"}], "unresolved": ["workspace"]}
    _ENV_CACHE[sid] = (now, stamp, value)
    return value


def _guard_environment(sid):
    """No run starts from the dashboard while an environment requirement is missing and not waived by the user."""
    from ..run import readiness
    _ENV_CACHE.pop(sid, None)
    readiness.require(sid)


def state(sid):
    sess = store.session(sid)
    if not sess:
        raise OqaError(f"No session {sid}")
    cases = [{**c, "result": None} if c["status"] in ("QUEUED", "RUNNING") and not c["verdict"] else c for c in store.cases(sid)]
    counts = Counter(c["verdict"] or c["status"] for c in cases)
    events = store.events(sid)
    starts = {c["id"]: c["started"] for c in cases if c["status"] == "DONE" and c["started"] is not None}
    case_timings = {e["case_id"]: e["data"]["seconds"] for e in events if e["kind"] == "case_timing"
                    and e["case_id"] in starts and e["at"] >= starts[e["case_id"]]}
    live_kinds = {"case_started", "case_done", "step_started", "step_finished", "batch_retry", "replay_requested", "replay"}
    activity = defaultdict(lambda: deque(maxlen=400))
    for event in events:
        if event["case_id"] and event["kind"] in live_kinds:
            activity[event["case_id"]].append(event)
    env = env_gate(sid)
    return {"session": sess, "cases": cases, "counts": counts, "sha": analyze.strategy_hash(sid),
            "pending_reviews": batch.pending_reviews(sid), "pending_triage": batch.pending_triage(sid), "env_gate": env,
            "runner_missing": sess["phase"] == "RUN" and not batch.active(sid) and not batch.pending_reviews(sid),
            "timing": (timing := _run_timing(sess, events, cases)), "stages": _stages(sess, events, timing),
            "blockers": (analyze.ready_to_confirm(sid) if sess["phase"] == "REVIEW" else []) + (
                [f"Môi trường: {i['id']} thiếu ({len(i['cases'])} case). {i['detail']}." for i in env["items"] if i["id"] in env["unresolved"]]
                if sess["phase"] == "REVIEW" else []),
            "events": [e for e in events if not e["case_id"]][-20:], "case_activity": {cid: list(items) for cid, items in activity.items()}, "case_timings": case_timings,
            "pending_replays": replay.pending(sid),
            "missing_evidence": batch.evidence_gaps(sid)}


def _start_batch(sid):
    """The dashboard starts the cases that already have a script; the coordinating CLI adds the rest and runs `oqa batch`."""
    threading.Thread(target=lambda: batch.run_session(sid, only_with_script=True, out=None), daemon=True).start()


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

    def _updates(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with suppress(OSError), store.conn() as c:
            previous = None
            for tick in range(40):
                version = c.execute("PRAGMA data_version").fetchone()[0]
                if version != previous:
                    self.wfile.write(b"event: change\ndata: {}\n\n")
                    previous = version
                elif tick % 10 == 0:
                    self.wfile.write(b": keepalive\n\n")
                if select([self.connection], [], [], 1.5)[0]:
                    return

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        route, q = url.path, {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            if route in ("/", "/index.html"):
                return self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
            if route == "/api/events":
                return self._send(200, store.events(q["session"], int(q.get("after", 0))))
            if route == "/api/sessions":
                return self._send(200, store.sessions(q.get("ws")))
            if route == "/api/state":
                return self._send(200, state(q["session"]))
            if route == "/api/updates":
                return self._updates()
            if route == "/api/workspaces":
                store.init()
                with store.conn() as c:
                    counts = dict(c.execute("SELECT ws, COUNT(*) FROM sessions GROUP BY ws").fetchall())
                return self._send(200, [{**workspace.load(w), "session_count": counts.get(w, 0),
                                         "saved_secrets": workspace.secret_keys(w)} for w in workspace.names()])
            if route in ("/api/image", "/api/file"):
                p = Path(q["path"]).resolve()
                if not p.is_relative_to(paths.home().resolve()) or not p.is_file():
                    return self._send(404, {"error": "not found"})
                content_type = mimetypes.guess_type(p.name)[0] if route == "/api/image" else "text/plain; charset=utf-8"
                return self._send(200, p.read_bytes(), content_type or "application/octet-stream")
            if route == "/api/report-download":
                from .. import report
                sess = store.session(q["session"])
                saved = Path(sess["data"]["report"]).resolve() if sess and (sess.get("data") or {}).get("report") else None
                p = saved if (q.get("existing") == "1" and saved and saved.is_file()) else Path(report.write(q["session"])).resolve()
                if not p.is_file():
                    return self._send(404, {"error": "Không tìm thấy file báo cáo."})
                data = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{urllib.parse.quote(p.name)}")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if route == "/api/scripts":
                ws = q["ws"]
                return self._send(200, {"scripts": regress.scripts(ws), "results": store.regressions(ws)})
            if route == "/api/knowledge":
                return self._send(200, store.knowledge(q["ws"]))
            if route == "/api/screens":
                data = sitemap.load(q["ws"], q.get("profile", "admin")) or {"actions": []}
                return self._send(200, sitemap.find(data, q.get("q", ""), limit=None))
            if route == "/api/sitemap-catalog":
                kind = q["kind"]
                status = q.get("status", "all")
                if kind not in {"menus", "views"} or status not in {"all", "active", "inactive"}:
                    raise OqaError("Danh mục hoặc trạng thái không hợp lệ.")
                data = sitemap.load(q["ws"], q.get("profile", "admin")) or {}
                return self._send(200, catalog.entries(data, kind, q.get("q", ""), status, q.get("entry", "all")))
            if route == "/api/sitemap-view":
                ws, profile = q["ws"], q.get("profile", "admin")
                data = sitemap.load(ws, profile) or {}
                return self._send(200, sitemap.standalone_view(batch.rpc_for(workspace.load(ws), "main", profile), data, int(q["id"])))
            if route == "/api/screen":
                ws, profile, xmlid = q["ws"], q.get("profile", "admin"), q["xmlid"]
                data = sitemap.load(ws, profile) or {}
                action = next((a for a in data.get("actions", []) if a["xmlid"] == xmlid), None)
                if action is None:
                    return self._send(404, {"error": "Không tìm thấy action trong sitemap của workspace."})
                screen = data.get("screens", {}).get(xmlid) or {}
                if screen.get("schema") != sitemap.SCREEN_SCHEMA:
                    screen = sitemap.screen(batch.rpc_for(workspace.load(ws), "main", profile), ws, profile, xmlid,
                                            include_model_fields_on_error=True)
                return self._send(200, {**screen, "menu": action["menu"], "view_mode": action["view_mode"]})
            return self._send(404, {"error": "unknown route"})
        except (OqaError, KeyError, ValueError) as e:
            return self._send(400, {"error": str(e)})

    @staticmethod
    def _notify(route, body):
        """Every click on the dashboard is an event the coordinating session can read (`session watch`): select, review, confirm,
        stop, hint, replay, resume, rerun, knowledge, workspace... A workspace-level action goes to that workspace's latest session."""
        sid = body.get("session")
        if not sid and body.get("ws"):
            latest = store.sessions(body["ws"], limit=1)
            sid = latest[0]["id"] if latest else None
        if not sid:
            return
        detail = {"route": route.removeprefix("/api/"), "case": body.get("case"),
                  "cases": sorted(k for k, v in (body.get("cases") or {}).items() if v)[:20] if isinstance(body.get("cases"), dict) else None,
                  "text": str(body.get("text") or "")[:200] or None, "delete": body.get("delete") or None}
        with suppress(sqlite3.Error, OSError):
            store.event(sid, "dashboard_action", None, {k: v for k, v in detail.items() if v is not None})      # not a case event: keeps the case timelines clean

    def do_POST(self):
        route = urllib.parse.urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if route != "/api/report":
            self._notify(route, body)
        try:
            sid = body.get("session")
            if route == "/api/select":
                store.select_review_cases(sid, body["cases"])
                return self._send(200, {"ok": True})
            if route == "/api/review":
                store.update_review_case(sid, body["case"], analysis=body.get("analysis"),
                                         decision=body.get("decision"), skip=body.get("skip"), answers=body.get("answers"))
                return self._send(200, {"ok": True})
            if route == "/api/env-waive":
                from ..run import readiness
                reason = str(body.get("reason") or "").strip()
                if not reason:
                    raise OqaError("Miễn một yêu cầu môi trường cần ghi lý do.")
                readiness.waive(sid, str(body.get("requirement") or ""), f"Xác nhận trên dashboard: {reason}")
                _ENV_CACHE.pop(sid, None)
                return self._send(200, {"ok": True})
            if route == "/api/confirm":
                _guard_environment(sid)
                analyze.confirm(sid, body["sha"])
                _start_batch(sid)
                return self._send(200, {"ok": True})
            if route == "/api/stop":
                batch.stop(sid)
                return self._send(200, {"ok": True})
            if route == "/api/replay":
                return self._send(202, {"queued": replay.request_manual(sid, body["case"])})
            if route in ("/api/resume", "/api/rerun", "/api/rerun-failed"):
                _guard_environment(sid)
                sess = analyze.require_confirmed(sid)
                phases = ("RUN", "STOPPED") if route == "/api/resume" else ("DONE", "STOPPED")
                if sess["phase"] not in phases:
                    raise OqaError("Chỉ chạy lại sau khi phiên đã hoàn tất hoặc dừng.")
                if batch.active(sid):
                    raise OqaError("Phiên vẫn đang có runner hoạt động.")
                with replay.idle_session(sid):
                    if route == "/api/rerun":
                        c = store.case(sid, body["case"])
                        if not c or not c["selected"] or c["status"] == "SKIPPED":
                            raise OqaError("Case chưa được chọn để chạy.")
                        store.update_case(sid, c["id"], status="QUEUED", verdict=None)
                    elif route == "/api/rerun-failed":
                        targets = [c for c in store.cases(sid) if c["selected"] and c["status"] != "SKIPPED" and c["verdict"] in ("FAIL", "BLOCKED")]
                        if not targets:
                            raise OqaError("Không có case FAIL hoặc BLOCKED để chạy lại.")
                        for c in targets:
                            store.update_case(sid, c["id"], status="QUEUED", verdict=None)
                    _start_batch(sid)
                return self._send(200, {"ok": True})
            if route == "/api/review-pass":
                done = batch.settle_review(sid, body["case"], str(body.get("action") or ""), str(body.get("reason") or ""))
                if body["action"] == "REJECT":
                    _start_batch(sid)
                elif done:
                    threading.Thread(target=batch.finish_if_ready, args=(sid,), daemon=True).start()
                return self._send(200, {"ok": True})
            if route == "/api/workspace":
                ws = str(body.get("name") or "").strip()
                payload = dict(body.get("data") or {})
                if "workers" in payload:
                    try:
                        payload["workers"] = max(1, min(16, int(payload["workers"])))
                    except (TypeError, ValueError) as exc:
                        raise OqaError("Số worker phải là số nguyên từ 1 đến 16.") from exc
                data = workspace.save(ws, payload)
                for key, pw in (body.get("passwords") or {}).items():
                    if pw:
                        workspace.set_secret(f"{ws}/{key}", pw)
                return self._send(200, {**data, "saved_secrets": workspace.secret_keys(ws)})
            if route == "/api/workspace-check":
                from ..odoo.rpc import Odoo
                ws_data = workspace.load(str(body.get("name") or "").strip())
                results = []
                for env_name in ws_data.get("envs") or {}:
                    try:
                        e = workspace.env(ws_data, env_name)
                    except OqaError as err:
                        results.append({"env": env_name, "profile": "", "ok": False, "detail": str(err)})
                        continue
                    for prof in ws_data.get("profiles") or {}:
                        try:
                            login, pw = workspace.credentials(ws_data, env_name, prof)
                            o = Odoo(e["url"], e["db"]).login(login, pw)
                            results.append({"env": env_name, "profile": prof, "ok": True,
                                            "detail": f"Odoo {o.server_version()} · DB {o.db}"})
                        except Exception as err:
                            results.append({"env": env_name, "profile": prof, "ok": False, "detail": str(err)})
                return self._send(200, {"results": results})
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
            if route == "/api/sitemap-refresh":
                ws, profile = body["ws"], body.get("profile", "admin")
                data = sitemap.build(batch.rpc_for(workspace.load(ws), "main", profile), ws, profile)
                return self._send(200, {"actions": len(data["actions"]), "menus": len(data["catalog"]["menus"]),
                                        "views": len(data["catalog"]["views"]), "notes": data["catalog"]["notes"]})
            if route == "/api/report":
                from .. import report
                return self._send(200, {"path": str(report.write(sid))})
            return self._send(404, {"error": "unknown route"})
        except (OqaError, KeyError) as e:
            return self._send(400, {"error": str(e)})


def serve(port=8888, open_browser=True, query=""):
    """Start the dashboard server. When the port is taken (another tool on 8888), fall back to a free one."""
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        if not port:
            raise
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    if open_browser:
        open_url(url + query)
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
