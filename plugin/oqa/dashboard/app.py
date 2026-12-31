"""The dashboard server: one fixed port (8787) on 127.0.0.1, the built page, a JSON API over `~/.odoo-test`, and the buttons' actions."""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .. import home, session, workspace
from ..browser import process
from ..browser import client
from ..errors import BLOCKED, FAILED, PAUSED, OqaError
from ..run import looks
from ..run import report as report_file
from ..testcase import bd_store, reader, store
from . import helper, inbox, jobs, readmodel, storage, testcase_rows
from .server import open_url

PORT = int(os.environ.get("ODOO_TEST_DASHBOARD_PORT") or 8787)      # fixed on purpose: one address to remember; the variable is for tests
PAGE = Path(__file__).parent / "web" / "index.html"
MAX_UPLOAD = 30 * 1024 * 1024
CONTINUE_TRIES = 10
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


def url(path="") -> str:
    return f"http://127.0.0.1:{PORT}/{path}"


def ping(timeout=1.0) -> bool:
    try:
        with urllib.request.urlopen(url("api/ping"), timeout=timeout) as response:
            return json.loads(response.read()).get("app") == "oqa-dashboard"
    except (urllib.error.URLError, OSError, ValueError):
        return False


def overview(timeout=15) -> dict | None:
    """The state the page shows, asked from the running server (only it knows its jobs). None when it does not answer."""
    try:
        with urllib.request.urlopen(url("api/overview"), timeout=timeout) as response:
            return json.loads(response.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None


def on_job_exit(job):
    """A run asks for the repairs itself while an agent listens. One that ended with exit PAUSED had nobody to ask, or has pictures to judge."""
    if job["argv"][:1] != ["run"]:
        return
    sid = job["session"]
    if job["exit"] in (FAILED, BLOCKED):
        doubtful = session.unreviewed(session.find(sid))
        if doubtful and not helper.reviews(sid):                             # the agent may still be on those the run asked about
            inbox.create("review", {"session": sid, "workspace": session.load(sid)[1]["workspace"], "cases": len(doubtful)})
        return
    if job["exit"] != PAUSED:
        return
    if any(r["type"] in ("repair", "look") and r["params"].get("session") == sid and r["status"] in ("pending", "running") for r in inbox.all_requests(50)):
        return
    if any((session.find(sid) / "repair").glob("*.patch.json")):              # answered while the run was ending: `done` starts it again
        return
    detail = readmodel.session_detail(sid)
    paused = detail["run"]["paused"] or {}
    parallel = job["argv"][job["argv"].index("--parallel") + 1] if "--parallel" in job["argv"] else None
    params = helper.repair_params(sid, detail["workspace"], paused, "--headless" in job["argv"], "--case" in job["argv"], parallel)
    if paused.get("mode") == "look":
        waiting = looks.pending(session.find(sid))
        inbox.create("look", {**{k: v for k, v in params.items() if k not in ("case", "command")}, "steps": len(waiting), "cases": len({row["case"] for row in waiting})})
        return
    inbox.create("repair", params)


def continue_run(params):
    """Return control to the server that owns the run, including its job tracking and next AI request. Nothing to do while the run goes on: it
    takes the answer by itself."""
    sid = home.valid_name(params["session"])
    folder = session.find(sid)
    if session.is_running(folder):
        return None
    action = "resume" if any((folder / "repair").glob("*.patch.json")) else "run"
    body = {"headless": params.get("headless", False), "parallel": params.get("parallel")}
    if params.get("single"):
        body["case"] = params["case"]
    request = urllib.request.Request(url(f"api/sessions/{sid}/{action}"), data=json.dumps(body).encode(), headers={"X-OQA": "1"})
    for left in reversed(range(CONTINUE_TRIES)):
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return json.load(reply)
        except (OSError, ValueError) as error:
            if session.is_running(folder):                                  # it saw the answer in its last look
                return None
            if not left or getattr(error, "code", None) != 400:               # 400: the run that just ended is still writing its report
                raise OqaError(f"Result saved. Could not continue the dashboard run: {error}. Run: oqa run {sid}") from error
        time.sleep(1)


def safe_name(name) -> str:
    return re.sub(r"[^\w.\- ]+", "_", Path(name).name).strip(" .") or "upload.xlsx"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    # -- plumbing -------------------------------------------------------------------------------------------------
    def send_bytes(self, status, body, kind="application/json; charset=utf-8", cache=False):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if not cache else "max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, status=200):
        self.send_bytes(status, json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"))

    def fail(self, message, status=400):
        self.send_json({"error": str(message)}, status)

    def allowed(self, write):
        """DNS-rebinding and cross-site guard: the Host must be ours, and a write must come from our page."""
        if self.headers.get("Host") not in HOSTS:
            return False
        origin = self.headers.get("Origin")
        if write and (self.headers.get("X-OQA") != "1" or (origin and urlparse(origin).netloc not in HOSTS)):
            return False
        return True

    def body(self) -> bytes:
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_UPLOAD:
            raise OqaError("The file is larger than 30 MB.")
        return self.rfile.read(size)

    def json_body(self) -> dict:
        raw = self.body()
        return json.loads(raw) if raw else {}

    def handle_request(self, write):
        parts = [unquote(p) for p in urlparse(self.path).path.strip("/").split("/") if p]
        query = parse_qs(urlparse(self.path).query)
        if not self.allowed(write):
            return self.fail("Forbidden", 403)
        try:
            routes = self.post_routes if write else self.get_routes
            found = routes(parts, query)
            if found is not None:
                self.send_json(found)
        except OqaError as error:
            self.fail(error)
        except (KeyError, ValueError, TypeError) as error:
            self.fail(f"Bad request: {error}")
        except FileNotFoundError as error:
            self.fail(error, 404)

    def do_GET(self):
        self.handle_request(False)

    def do_POST(self):
        self.handle_request(True)

    # -- reads ----------------------------------------------------------------------------------------------------
    def get_routes(self, parts, query):
        if not parts:
            return self.page()
        if parts[0] != "api":
            return self.fail("Not found", 404)
        route = parts[1:]
        if route == ["ping"]:
            return {"app": "oqa-dashboard", "pid": os.getpid()}
        if route == ["overview"]:
            return readmodel.overview()
        if route == ["storage"]:
            return storage.overview()
        if route[:1] == ["workspaces"] and len(route) == 3 and route[2] == "bd":
            from ..testcase import bd_context
            workspace.load(route[1])
            if query.get("page"):
                return bd_store.show(route[1], query["page"][0])
            return bd_context.context(route[1])
        if route[:1] == ["analyses"] and len(route) == 3:
            return readmodel.analysis_detail(route[1], route[2])
        if route[:1] == ["jobs"] and len(route) == 2:
            return jobs.get(route[1]) or self.fail("No such job", 404)
        if route[:1] == ["requests"] and len(route) == 2:
            return inbox.load(route[1]) or self.fail("No such request", 404)
        if route[:1] == ["sessions"] and len(route) >= 2:
            return self.session_reads(route[1], route[2:], query)
        return self.fail("Not found", 404)

    def page(self):
        if not PAGE.is_file():
            return self.send_bytes(503, "The dashboard page is not built: run `npm run build` in plugin/dashboard-ui.".encode(), "text/plain; charset=utf-8")
        self.send_bytes(200, PAGE.read_bytes(), "text/html; charset=utf-8")

    def session_reads(self, sid, rest, query):
        if not rest:
            return readmodel.session_detail(sid)
        folder = session.find(sid)
        if rest == ["live.png"]:
            return self.live_picture(folder, (query.get("case") or [""])[0])
        if rest == ["file"]:
            return self.evidence_file(folder, (query.get("path") or [""])[0])
        if rest == ["testcase"]:
            return testcase_rows.rows(folder, (query.get("case") or [""])[0])
        if rest == ["source.xlsx"]:
            return self.send_bytes(200, testcase_rows.workbook(folder).read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        if rest == ["report.xlsx"]:
            target = report_file.write(folder)
            self.send_bytes(200, target.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            return storage.mark_exported(folder)
        return self.fail("Not found", 404)

    def live_picture(self, folder, case_id):
        """A screenshot of the browser of a case as it is now: what the evidence panel shows while it runs."""
        state = home.read_json(session.state_file(folder, home.valid_name(case_id))) if case_id else None
        name = session.browser_name(folder.name, (state or {}).get("browser", 1))
        if not client.idle(client.meta(name)):                       # never queue pictures behind a long command: they would slow the run
            return self.fail("No browser is open for this session, or it is busy", 404)
        try:
            path = client.call(name, "capture", {"name": "live"}, timeout=15)["path"]
        except (OqaError, OSError):
            return self.fail("No browser is open for this session", 404)
        self.send_bytes(200, Path(path).read_bytes(), "image/png")

    def evidence_file(self, folder, relative):
        target = (folder / relative).resolve()
        if not target.is_relative_to(folder.resolve()) or target.suffix.lower() not in (".png", ".jpg") or not target.is_file():
            return self.fail("Not found", 404)
        self.send_bytes(200, target.read_bytes(), "image/png", cache=True)

    # -- actions --------------------------------------------------------------------------------------------------
    def post_routes(self, parts, query):
        if parts[:1] != ["api"]:
            return self.fail("Not found", 404)
        route = parts[1:]
        if route == ["workspaces"]:
            return self.create_workspace(self.json_body())
        if route[:1] == ["workspaces"] and len(route) == 3:
            return self.workspace_action(route[1], route[2])
        if route[:1] == ["analyses"] and len(route) == 4 and route[3] == "session":
            return self.open_session(route[1], route[2])
        if route[:1] == ["analyses"] and len(route) == 4 and route[3] == "answers":
            return self.answer_questions(route[1], route[2], self.json_body())
        if route == ["uploads"]:
            return self.upload(unquote(self.headers.get("X-Filename", "upload.xlsx")), self.body())
        if route == ["requests"]:
            body = self.json_body()
            return inbox.create(body["type"], body.get("params") or {})
        if route[:1] == ["sessions"] and len(route) == 3:
            return self.session_action(route[1], route[2], self.json_body())
        return self.fail("Not found", 404)

    def open_session(self, ws, analysis_id):
        """The session of an analysis (made now when there is none). Fast and mechanical: the agent is not needed to open one."""
        current = store.load(ws, analysis_id)
        existing = readmodel.matching_session(ws, current)
        folder = existing or session.create(ws, analysis_id)
        return {"session": folder.name, "created": existing is None}

    def confirm_cases(self, sid, body):
        """The cases the user runs. Scripts were written during analysis; a case without one is driven by the AI while it runs."""
        folder, _, analysis = session.load(sid)
        ready = {c["id"] for c in analysis["cases"] if c["verdict"] == "ready"}
        chosen = [c for c in body.get("cases") or [] if c in ready]
        if not chosen:
            raise OqaError("Choose at least one ready case to test.")
        session.confirm(folder, chosen)
        return {"confirmed": chosen}

    def answer_questions(self, ws, analysis_id, body):
        """Keep the user's answers and the cases to skip with the analysis, and ask the agent to analyse again with all of them at once."""
        store.load(ws, analysis_id)
        previous = store.skipped(ws, analysis_id)
        rows = store.save_answers(ws, analysis_id, body.get("answers") or [])
        left_out = store.save_skipped(ws, analysis_id, body.get("skipped") or [])
        if not rows and not left_out and not previous:
            raise OqaError("Nothing to send: answer a question or skip a case first.")
        return inbox.create("answer", {"workspace": ws, "analysis": analysis_id, "answers": len(rows), "skipped": len(left_out)})

    def create_workspace(self, body):
        data = workspace.create(body["name"], body["url"], body["db"], body["login"], body["password"])
        return {"workspace": data["name"], "odooVersion": data["odoo_version"]}

    def workspace_action(self, name, action):
        if action == "bd":
            workspace.load(name)
            if self.headers.get("X-Filename"):
                filename = safe_name(unquote(self.headers["X-Filename"]))
                if Path(filename).suffix.lower() not in reader.EXCEL:
                    raise OqaError("Only .xlsx and .xlsm files can be analysed.")
                uploads = bd_store.folder(name) / "uploads"
                uploads.mkdir(exist_ok=True)
                target = uploads / filename
                pending = uploads / (home.new_id("~$") + target.suffix)
                try:
                    pending.write_bytes(self.body())
                    reader.read(pending)
                    pending.replace(target)
                finally:
                    pending.unlink(missing_ok=True)
                bd_store.register(name, uploads)
            else:
                path = self.json_body().get("path", "").strip()
                if path:
                    bd_store.register(name, path)
            if not bd_store.roots(name):
                raise OqaError("Register a Basic Design file or folder first.")
            return inbox.create("bd", {"workspace": name})
        if action == "update":
            body = self.json_body()
            data = workspace.update(name, body.get("url", ""), body.get("db", ""), body.get("login", ""), body.get("password", ""),
                                    profile=body.get("profile") or "admin")
            return {"workspace": data["name"], "odooVersion": data["odoo_version"]}
        if action == "remove-profile":
            workspace.remove_profile(name, self.json_body()["profile"])
            return {"workspace": name}
        if action == "check":
            return {"checks": workspace.check(name)}
        if action == "sitemap":
            built = workspace.sitemap(name)
            return {"actions": len(built["actions"]), "builtAt": built["built"]}
        return self.fail("Not found", 404)

    def upload(self, name, data):
        name = safe_name(name)
        if Path(name).suffix.lower() not in reader.EXCEL:
            raise OqaError("Only .xlsx and .xlsm files can be analysed.")
        target = home.require() / "uploads" / f"{home.new_id()}-{name}"
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
        return {"path": str(target), "name": name, "size": len(data)}

    def session_action(self, sid, action, body):
        session.find(sid)
        cases = [x for case in (body.get("cases") or []) for x in ("--case", case)]
        if action == "confirm":
            return self.confirm_cases(sid, body)
        if action in ("accept", "reject"):
            return jobs.run(["run", sid, f"--{action}", body.get("case") or ""], f"run {action}", sid)
        if action == "delete":
            return storage.delete(sid)
        if action in ("approve", "check"):
            argv = ["recipe", action, sid, *cases] + (["--offline"] if body.get("offline") else [])
            return jobs.run(argv, f"recipe {action}", sid)
        if action in ("run", "resume", "rerun"):
            if jobs.running_for(sid):
                if action == "rerun" and body.get("case"):             # the run that goes on takes it
                    return jobs.run(["run", sid, "--case", body["case"], "--rerun"], "run again", sid)
                raise OqaError("This session is already running.")
            argv = ["run", sid, "--no-live", "--wait-ai"] + (["--headless"] if body.get("headless") else [])
            argv += ["--parallel", str(int(body["parallel"]))] if body.get("parallel") else []
            argv += ["--resume"] * (action == "resume") + ["--rerun"] * (action == "rerun")
            argv += ["--case", body["case"]] if body.get("case") else []
            return jobs.run(argv, f"run {action}", sid, on_exit=on_job_exit)
        if action == "stop":
            return jobs.run(["run", sid, "--stop"], "run stop", sid)
        if action == "report":
            return {"path": str(report_file.write(session.find(sid)))}
        return self.fail("Not found", 404)


def serve(open_path=None, announce=print):
    """Run in the foreground until Ctrl+C. Fails clearly when the port belongs to something else."""
    if ping():
        announce(f"The dashboard is already running: {url()}")
        return False
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as error:
        raise OqaError(f"Port {PORT} is in use by another program ({error}). Close it, then run `oqa dashboard` again.") from error
    home.write_json(home.require() / "dashboard.json", {"pid": os.getpid(), "port": PORT, "started": time.time()})
    announce(f"Dashboard: {url()}")
    if open_path is not None:
        open_url(url(open_path))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return True


def ensure_running(open_path=None, wait=15) -> str:
    """Make sure the dashboard is up (start it in the background if not) and optionally open a page. Returns its URL."""
    if not ping():
        process.spawn_detached("oqa.dashboard.app", log=(home.require() / "dashboard.log").open("ab"))
        end = time.time() + wait
        while time.time() < end and not ping():
            time.sleep(0.2)
        if not ping():
            raise OqaError(f"The dashboard did not start. See {home.require() / 'dashboard.log'}")
    if open_path is not None:
        open_url(url(open_path))
    return url(open_path or "")


if __name__ == "__main__":
    try:
        serve()
    except OqaError as error:
        print(error, file=sys.stderr)
        sys.exit(1)
