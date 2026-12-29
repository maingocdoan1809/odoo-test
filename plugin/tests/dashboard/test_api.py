import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from oqa import home, session
from oqa.dashboard import app, inbox, jobs, readmodel
from tests.test_recipe import write_recipe
from recipes import GOOD


@pytest.fixture
def dash(monkeypatch, ready_home):
    """The real dashboard handler on a free port (the fixed 8787 may be taken). Returns a small client."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    port = server.server_port
    monkeypatch.setattr(app, "HOSTS", {f"127.0.0.1:{port}", f"localhost:{port}"})
    threading.Thread(target=server.serve_forever, daemon=True).start()

    class Client:
        base = f"http://127.0.0.1:{port}"

        def call(self, path, body=None, headers=None, method=None, raw=None):
            data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            request = urllib.request.Request(self.base + path, data, headers or {}, method=method or ("POST" if data is not None else "GET"))
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    payload = response.read()
                    return response.status, (json.loads(payload) if "json" in response.headers["Content-Type"] else payload)
            except urllib.error.HTTPError as error:
                payload = error.read()
                return error.code, (json.loads(payload) if payload[:1] == b"{" else payload)

        def post(self, path, body=None, **kw):
            return self.call(path, body if body is not None else {}, {"X-OQA": "1", "Content-Type": "application/json", **kw.pop("headers", {})}, **kw)

    yield Client()
    server.shutdown()
    server.server_close()


def test_the_server_refuses_foreign_hosts_and_writes_that_do_not_come_from_its_page(dash):
    assert dash.call("/api/ping")[1]["app"] == "oqa-dashboard"
    assert dash.call("/api/ping", headers={"Host": "evil.example:8787"})[0] == 403                 # DNS rebinding
    assert dash.call("/api/requests", {"type": "analyze"}, {"Content-Type": "application/json"})[0] == 403    # no X-OQA header
    assert dash.post("/api/requests", {"type": "analyze"}, headers={"Origin": "http://evil.example"})[0] == 403


def test_the_page_is_served_at_the_root_or_says_how_to_build_it(dash, monkeypatch, tmp_path):
    page = tmp_path / "index.html"
    page.write_text("<html>oqa</html>")
    monkeypatch.setattr(app, "PAGE", page)
    assert dash.call("/")[1] == b"<html>oqa</html>"
    monkeypatch.setattr(app, "PAGE", tmp_path / "missing.html")
    status, body = dash.call("/")
    assert status == 503 and b"npm run build" in body


def test_a_workspace_is_created_with_the_password_checked_and_listed(dash, odoo):
    body = {"name": "rtd", "url": odoo.url, "db": "demo", "login": "admin", "password": "wrong"}
    status, error = dash.post("/api/workspaces", body)
    assert status == 400 and "refused" in error["error"] and dash.call("/api/overview")[1]["workspaces"] == []
    status, made = dash.post("/api/workspaces", {**body, "password": "secret"})
    assert status == 200 and made == {"workspace": "rtd", "odooVersion": 17}
    listed = dash.call("/api/overview")[1]["workspaces"][0]
    assert (listed["name"], listed["db"], listed["login"], listed["sitemap"]) == ("rtd", "demo", "admin", None)
    assert "secret" not in json.dumps(dash.call("/api/overview")[1])                              # a password never leaves the server
    assert dash.post("/api/workspaces/rtd/check")[1]["checks"][0]["ok"] is True
    assert dash.post("/api/workspaces/rtd/sitemap")[1]["actions"] == 0
    assert dash.call("/api/overview")[1]["workspaces"][0]["sitemap"]["actions"] == 0


def test_screens_read_before_the_first_full_sitemap_do_not_break_the_page(dash, odoo, ready_home):
    dash.post("/api/workspaces", {"name": "rtd", "url": odoo.url, "db": "demo", "login": "admin", "password": "secret"})
    (ready_home / "workspaces" / "rtd" / "sitemap.main.admin.json").write_text('{"actions": [], "screens": {}}', encoding="utf-8")
    status, page = dash.call("/api/overview")
    assert status == 200 and page["workspaces"][0]["sitemap"] is None


def test_an_upload_is_kept_under_the_home_and_only_workbooks_are_accepted(dash, ready_home):
    status, saved = dash.post("/api/uploads", raw=b"PK-bytes", headers={"X-Filename": "ban%20h%C3%A0ng.xlsx"})
    assert status == 200 and saved["name"] == "ban hàng.xlsx" and (ready_home / "uploads").is_dir()
    assert open(saved["path"], "rb").read() == b"PK-bytes"
    assert dash.post("/api/uploads", raw=b"x", headers={"X-Filename": "notes.txt"})[0] == 400
    traversal = dash.post("/api/uploads", raw=b"x", headers={"X-Filename": "..%2F..%2Fevil.xlsx"})[1]
    assert traversal["name"] == "evil.xlsx" and str(ready_home / "uploads") in traversal["path"]        # a path in the name cannot leave the folder


def test_a_request_for_the_agent_goes_pending_running_done_and_shows_when_an_agent_listens(dash, ready_home):
    assert dash.post("/api/requests", {"type": "teleport"})[0] == 400
    made = dash.post("/api/requests", {"type": "analyze", "params": {"workspace": "rtd", "file": "/x.xlsx"}})[1]
    assert (made["status"], made["skill"]) == ("pending", "odoo-test:analyze")
    assert dash.call("/api/overview")[1]["agent"]["connected"] is False
    taken = inbox.take_next()
    assert taken["id"] == made["id"] and taken["status"] == "running" and inbox.take_next() is None
    assert dash.call("/api/overview")[1]["agent"]["connected"] is True                          # taking a request is the agent's heartbeat
    home.write_json(inbox.heartbeat_file(), {"seen": 1})                                        # heartbeat expired while working: still busy
    agent = dash.call("/api/overview")[1]["agent"]
    assert agent["connected"] is False and agent["busy"] is True
    inbox.note(made["id"], "reading the workbook")
    assert dash.call("/api/overview")[1]["agent"]["connected"] is True                          # writing a note refreshes the heartbeat
    inbox.finish(made["id"], True, "stored a-1", {"analysis": "a-1"})
    assert dash.call("/api/overview")[1]["agent"]["busy"] is False
    done = dash.call("/api/requests/" + made["id"])[1]
    assert done["status"] == "done" and [m["text"] for m in done["messages"]][-2:] == ["reading the workbook", "stored a-1"] and done["result"] == {"analysis": "a-1"}


def test_design_upload_and_folder_use_the_workspace_queue(dash, started, tmp_path, capsys):
    from tests.testcase.test_bd import draft, workbook
    from oqa.cli import main
    from oqa.testcase import bd_store
    route = "/api/workspaces/rtd/bd"
    assert dash.post(route, {})[0] == 400
    assert dash.post(route, {"path": str(tmp_path / "missing")})[0] == 400
    headers = {"X-Filename": "design.xlsx"}
    payload = workbook(tmp_path / "design.xlsx").read_bytes()
    assert dash.post(route, headers=headers, raw=payload)[0] == 200
    assert dash.post(route, headers=headers, raw=b"broken")[0] == 400
    assert bd_store.status("rtd")[0]["state"] == "new"
    assert dash.call(route)[1]["pending"][0]["source"] == "design.xlsx"
    assert main(["dashboard", "next"]) == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["skill"] == "odoo-test:bd" and "oqa bd status --ws rtd" in reply["instruction"]
    done = ["dashboard", "done", reply["request"]["id"]]
    assert main(done) == 2
    read = bd_store.read("rtd", bd_store.status("rtd")[0]["path"])
    bd_store.submit("rtd", draft(read))
    assert main(done) == 2
    bd_store.skip("rtd", read["key"], "History", "Change log")
    assert main(done) == 0
    assert dash.post(route, {"path": str(tmp_path)})[1]["params"]["workspace"] == "rtd"


def test_a_message_of_the_user_is_taken_before_other_work_and_answered_on_the_page(dash, capsys):
    from oqa.cli import main
    dash.post("/api/requests", {"type": "analyze", "params": {"workspace": "rtd", "file": "/x.xlsx"}})
    for text in ("", "   ", "x" * 5000, None):
        assert dash.post("/api/requests", {"type": "chat", "params": {"text": text}})[0] == 400
    made = dash.post("/api/requests", {"type": "chat", "params": {"text": "Sao case {1} sai?", "about": "session s-1"}})[1]
    assert main(["dashboard", "next"]) == 0
    taken = json.loads(capsys.readouterr().out)
    assert taken["request"]["id"] == made["id"] and "Sao case {1} sai?" in taken["instruction"] and "session s-1" in taken["instruction"]
    assert main(["dashboard", "done", made["id"], "--message", "Do trùng số"]) == 0
    assert dash.call("/api/requests/" + made["id"])[1]["messages"][-1]["text"] == "Do trùng số"


def test_the_agent_can_say_what_it_does_outside_any_request(dash, monkeypatch):
    from oqa.cli import main
    monkeypatch.setattr(inbox, "KEPT_NOTES", 2)
    for text in ("một", "hai", "ba"):
        assert main(["dashboard", "note", "--kind", "thought", "--message", text]) == 0
    assert [(n["text"], n["kind"]) for n in dash.call("/api/overview")[1]["notes"]] == [("hai", "thought"), ("ba", "thought")]


def test_the_agent_commands_print_a_skill_instruction_per_request(ready_home, capsys):
    from oqa.cli import main
    inbox.create("repair", {"session": "s-1", "case": "TC-1", "command": "c3"})
    assert main(["dashboard", "next"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["skill"] == "odoo-test:run" and "s-1" in out["instruction"] and "TC-1" in out["instruction"] and "c3" in out["instruction"]
    assert main(["dashboard", "next"]) == 0 and json.loads(capsys.readouterr().out) == {"request": None}
    made = inbox.create("answer", {"workspace": "rtd", "analysis": "a-1"})
    assert main(["dashboard", "done", made["id"], "--message", "analysed"]) == 0
    assert inbox.load(made["id"])["status"] == "done"


def logged(folder, *rows):
    path = folder / "browser" / "commands.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    for seq, row in enumerate(rows, 1):
        path.open("a", encoding="utf-8").write(json.dumps({"seq": seq, "at": "2026-12-21 14:00:%02d" % seq, **row}) + "\n")


def test_a_session_reads_as_ready_paused_then_done_with_progress_and_the_log_of_each_step(dash, session_id):
    write_recipe(session_id, GOOD)
    folder = session.find(session_id)
    detail = dash.call("/api/sessions/" + session_id)[1]
    assert (detail["phase"], detail["approved"]) == ("ready", False)
    case = detail["cases"][0]
    assert (case["recipe"], case["commands"], case["writes"], case["approved"]) == (True, 8, 4, False)
    logged(folder, {"event": "command", "case": "TC-SO-01", "command": "c1", "step": 1, "op": "menu", "input": {"path": "Bán hàng"}},
           {"event": "output", "case": "TC-SO-01", "command": "c1", "ok": True, "ms": 1200, "message": None, "data": None, "actual": None},
           {"event": "command", "case": "TC-SO-01", "command": "c2", "step": 1, "op": "expect.text", "input": {"text": "Báo giá", "op": "text"}})
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "RUNNING", "reason": "", "cursor": 1, "steps": {}, "paused": None})
    detail = dash.call("/api/sessions/" + session_id)[1]
    log = detail["stepLog"]["TC-SO-01"]["1"]
    assert [e["command"] for e in log] == ["c1", "c2"] and log[0]["ms"] == 1200 and log[0]["running"] is False
    assert log[1]["running"] is True and log[1]["input"] == {"text": "Báo giá"}                  # the internal `op` key is not shown
    assert detail["run"]["done"] == 1 and detail["run"]["total"] == 8
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PAUSED", "cursor": 2, "steps": {}, "paused": {"case": "TC-SO-01", "command": "c3"}})
    detail = dash.call("/api/sessions/" + session_id)[1]
    assert detail["phase"] == "paused" and detail["run"]["paused"]["command"] == "c3"
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "cursor": 4, "steps": {}, "paused": None})
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "PASS", "reason": "", "steps": [], "paused": None})
    detail = dash.call("/api/sessions/" + session_id)[1]
    assert detail["phase"] == "done" and detail["run"]["done"] == 8 and detail["results"]["TC-SO-01"]["status"] == "PASS"


def test_pictures_are_served_only_from_inside_the_session_and_the_report_is_made_on_demand(dash, session_id, tmp_path):
    folder = session.find(session_id)
    (folder / "browser" / "evidence").mkdir(parents=True)
    (folder / "browser" / "evidence" / "a.png").write_bytes(b"\x89PNG-bytes")
    (tmp_path / "outside.png").write_bytes(b"x")
    assert dash.call(f"/api/sessions/{session_id}/file?path=browser/evidence/a.png")[1] == b"\x89PNG-bytes"
    assert dash.call(f"/api/sessions/{session_id}/file?path=../../../../../..{tmp_path}/outside.png")[0] == 404
    assert dash.call(f"/api/sessions/{session_id}/file?path=session.json")[0] == 404
    assert dash.call(f"/api/sessions/{session_id}/live.png")[0] == 404                         # no browser is open for it
    status, body = dash.call(f"/api/sessions/{session_id}/report.xlsx")
    assert status == 404 and "run it first" in body["error"]                                  # nothing has run yet


def test_the_buttons_that_need_no_agent_run_the_cli_as_a_job(dash, session_id):
    write_recipe(session_id, GOOD)
    job = dash.post(f"/api/sessions/{session_id}/approve", {"cases": ["TC-SO-01"], "offline": True})[1]
    live = jobs.get(job["id"])
    jobs.wait(live, 60)
    assert live["status"] == "done", live["output"]
    assert dash.call("/api/jobs/" + job["id"])[1]["output"][0].startswith("Approved 1 case")
    assert dash.call("/api/sessions/" + session_id)[1]["approved"] is True
    assert dash.post(f"/api/sessions/{session_id}/approve", {"cases": ["NOPE"], "offline": True})[0] == 200
    failed = jobs.wait(jobs.get(dash.post(f"/api/sessions/{session_id}/approve", {"cases": ["NOPE"], "offline": True})[1]["id"]), 60)
    assert failed["status"] == "failed" and "Not a ready case" in " ".join(failed["output"])


def test_ids_carry_their_creation_time(ready_home):
    assert readmodel.id_epoch("s-20261221-142715-73e9") > readmodel.id_epoch("s-20261221-142714-aaaa") > 0
    assert readmodel.id_epoch("nonsense") == 0.0


def test_a_run_that_pauses_asks_the_agent_for_a_repair(session_id, ready_home):
    jobs_job = {"argv": ["run", session_id], "exit": 20, "session": session_id}
    folder = session.find(session_id)
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PAUSED", "cursor": 2, "steps": {}, "paused": {"case": "TC-SO-01", "command": "c3"}})
    app.on_job_exit(jobs_job)
    app.on_job_exit(jobs_job)                                                                   # a second exit does not ask twice
    repairs = [r for r in inbox.all_requests() if r["type"] == "repair"]
    assert len(repairs) == 1 and repairs[0]["params"]["case"] == "TC-SO-01" and repairs[0]["params"]["command"] == "c3"
    app.on_job_exit({"argv": ["run", session_id], "exit": 0, "session": session_id})
    assert len([r for r in inbox.all_requests() if r["type"] == "repair"]) == 1


def test_feedback_keeps_answers_and_skipped_cases_with_the_analysis_and_asks_the_agent_once(dash, started, session_id):
    from oqa.testcase import store
    analysis_id, _ = started
    assert dash.post(f"/api/analyses/rtd/{analysis_id}/answers", {"answers": [], "skipped": []})[0] == 400            # nothing to send
    body = {"answers": [{"case": "TC-SO-01", "question": "Dữ liệu mẫu là gì?", "ref": "TC!B5", "answer": "  Khách Azure Interior  "},
                        {"case": "TC-SO-01", "question": "Bỏ trống", "ref": "TC!B5", "answer": "   "}],
            "skipped": ["TC-SO-02", "TC-SO-02", "TC-SO-03"]}
    status, request = dash.post(f"/api/analyses/rtd/{analysis_id}/answers", body)
    assert status == 200 and (request["type"], request["skill"]) == ("answer", "odoo-test:analyze")
    assert request["params"] == {"workspace": "rtd", "analysis": analysis_id, "answers": 1, "skipped": 2}           # one request for everything
    assert [a["answer"] for a in store.answers("rtd", analysis_id)] == ["Khách Azure Interior"] and store.skipped("rtd", analysis_id) == ["TC-SO-02", "TC-SO-03"]
    detail = dash.call(f"/api/analyses/rtd/{analysis_id}")[1]
    assert detail["skipped"] == ["TC-SO-02", "TC-SO-03"] and detail["answers"][0]["case"] == "TC-SO-01"
    assert len([r for r in inbox.all_requests() if r["type"] == "answer"]) == 1


def test_the_agent_reads_the_feedback_in_one_command_and_gets_the_instruction(ready_home, started, session_id, capsys):
    from oqa.cli import main
    from oqa.testcase import store
    analysis_id, _ = started
    store.save_answers("rtd", analysis_id, [{"case": "TC-SO-01", "question": "Q?", "answer": "A"}])
    store.save_skipped("rtd", analysis_id, ["TC-SO-09"])
    assert main(["--json", "analyze", "answers", analysis_id, "--ws", "rtd"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["skipped"] == ["TC-SO-09"] and data["answers"][0]["answer"] == "A"
    inbox.create("answer", {"workspace": "rtd", "analysis": analysis_id, "answers": 1, "skipped": 1})
    assert main(["dashboard", "next"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["skill"] == "odoo-test:analyze" and analysis_id in out["instruction"] and "Người dùng bỏ qua" in out["instruction"]
    assert f'oqa analyze answers {analysis_id} --ws rtd' in out["instruction"] and '"analysis"' in out["instruction"]


def test_a_session_is_opened_from_an_analysis_without_the_agent_and_only_once(dash, started, session_id):
    analysis_id, _ = started                                                                           # session_id already opened one
    status, again = dash.post(f"/api/analyses/rtd/{analysis_id}/session")
    assert status == 200 and again == {"session": session_id, "created": False}
    assert dash.post("/api/analyses/rtd/a-none/session")[0] == 400


def test_new_analysis_does_not_reuse_old_recipes(dash, started, session_id):
    from oqa.testcase import store
    aid = started[0]
    data = store.load("rtd", aid)
    data["cases"][0]["data"] = "updated customer"
    home.write_json(store.existing("rtd", aid) / "analysis.json", data)
    assert readmodel.analysis_detail("rtd", aid)["currentSession"] is None
    status, response = dash.post(f"/api/analyses/rtd/{aid}/session")
    assert status == 200 and response["created"] and response["session"] != session_id
    assert readmodel.analysis_detail("rtd", aid)["currentSession"] == response["session"]


def test_answers_with_the_same_question_keep_their_references(dash, started, session_id):
    from oqa.testcase import store
    aid = started[0]
    rows = [{"case": "TC-SO-01", "question": "Which customer?", "ref": ref, "answer": value}
            for ref, value in [("TC!B5", "first"), ("TC!B6", "second")]]
    assert dash.post(f"/api/analyses/rtd/{aid}/answers", {"answers": rows})[0] == 200
    assert [a["answer"] for a in store.answers("rtd", aid)] == ["first", "second"]


def test_dashboard_continues_once_after_agent_records_drive(dash, session_id, monkeypatch, tmp_path):
    from oqa.cli import main
    from oqa.run import drive
    folder, _, analysis = session.load(session_id)
    case = analysis["cases"][0]
    request = {"case": case["id"], "command": "drive", "mode": "drive", "error": "no script"}
    home.write_json(folder / "run-state/TC-SO-01.json", drive.waiting(case, request)[0])
    app.on_job_exit({"argv": ["run", session_id, "--headless"], "exit": 20, "session": session_id})
    task = inbox.take_next()
    assert task["params"]["mode"] == "drive"
    done = ["dashboard", "done", task["id"]]
    assert main(done) == 2
    record = tmp_path / "steps.json"
    (folder / "seen.png").write_bytes(b"png")
    home.write_json(record, {"steps": [{"n": s["n"], "status": "PASS", "actual": "OK", "shots": ["seen.png"]} for s in case["steps"]]})
    assert main(["run", session_id, "--case", case["id"], "--record", str(record)]) == 0
    monkeypatch.setattr(app, "PORT", int(dash.base.split(":")[-1]))
    runs = []
    monkeypatch.setattr(jobs, "run", lambda argv, *a, **kw: runs.append(argv) or {"id": "job"})
    assert main(done) == 0
    assert main(done) == 2
    assert runs == [["run", session_id, "--no-live", "--wait-ai", "--headless"]]


def test_choosing_cases_narrows_the_scope_and_asks_the_agent_for_nothing(dash, two_cases):
    from oqa.dashboard import inbox as box
    assert dash.post(f"/api/sessions/{two_cases}/confirm", {"cases": ["TC-NOPE"]})[0] == 400
    status, made = dash.post(f"/api/sessions/{two_cases}/confirm", {"cases": ["TC-SO-01"]})
    assert status == 200 and made == {"confirmed": ["TC-SO-01"]}
    assert dash.call(f"/api/sessions/{two_cases}")[1]["scope"] == ["TC-SO-01"]
    assert dash.post(f"/api/sessions/{two_cases}/confirm", {"cases": ["TC-SO-01", "TC-SO-02"]})[0] == 200 and box.all_requests() == []


def test_a_run_covers_only_the_confirmed_cases(dash, two_cases, capsys):
    from oqa.cli import main
    assert dash.post(f"/api/sessions/{two_cases}/confirm", {"cases": ["TC-SO-01"]})[0] == 200
    detail = dash.call(f"/api/sessions/{two_cases}")[1]
    assert detail["unapproved"] == [] and detail["runnable"] == ["TC-SO-01"]                          # TC-SO-02 is out of scope, so not "missing"
    assert main(["run", two_cases, "--case", "TC-SO-02", "--headless", "--no-live"]) == 2             # out of scope: not run


@pytest.fixture
def paused(dash, two_cases, monkeypatch):
    """(session folder, the repair request the agent took, commands the dashboard started) for a control that was not found."""
    from oqa.run.engine import new_state
    folder, _, _ = session.load(two_cases)
    pause = {"case": "TC-SO-01", "command": "c3", "op": "click", "args": {"label": "Confirm"}, "error": "not found"}
    home.write_json(folder / "run-state/TC-SO-01.json", {**new_state(), "status": "PAUSED", "reason": "not found", "paused": pause})
    app.on_job_exit({"argv": ["run", two_cases, "--headless", "--parallel", "2"], "exit": 20, "session": two_cases})
    monkeypatch.setattr(app, "PORT", int(dash.base.split(":")[-1]))
    runs = []
    monkeypatch.setattr(jobs, "run", lambda argv, *a, **kw: runs.append(argv) or {"id": "job"})
    return folder, inbox.take_next(), runs


def test_a_repaired_locator_continues_the_run_without_the_user(paused, capsys):
    from oqa.cli import main
    folder, task, runs = paused
    assert main(["dashboard", "done", task["id"]]) == 2 and "TC-SO-01.patch.json" in capsys.readouterr().err       # nothing was repaired yet
    home.write_json(session.patch_file(folder, "TC-SO-01"), {"args": {"label": "Validate"}})
    assert main(["dashboard", "done", task["id"]]) == 0
    assert runs == [["run", folder.name, "--no-live", "--wait-ai", "--headless", "--parallel", "2", "--resume"]]


def test_a_repair_given_up_blocks_its_case_and_the_run_goes_on(paused):
    from oqa.cli import main
    folder, task, runs = paused
    assert main(["dashboard", "fail", task["id"], "--message", "no such button"]) == 0
    state = home.read_json(folder / "run-state/TC-SO-01.json")
    assert (state["status"], state["reason"], state["paused"]) == ("BLOCKED", "no such button", None)
    assert home.read_json(folder / "results/TC-SO-01.json")["status"] == "BLOCKED"
    assert runs == [["run", folder.name, "--no-live", "--wait-ai", "--headless", "--parallel", "2"]]


@pytest.mark.parametrize("word", ["done", "fail"])
def test_a_run_the_user_stopped_does_not_continue(paused, word):
    from oqa.cli import main
    folder, task, runs = paused
    home.write_json(session.patch_file(folder, "TC-SO-01"), {"args": {"label": "Validate"}})
    (folder / "stop").write_text("stop")
    assert main(["dashboard", word, task["id"]]) == 0
    assert runs == [] and home.read_json(folder / "run-state/TC-SO-01.json")["status"] == "PAUSED"


def test_a_refused_repair_is_told_at_once_and_prepared_data_starts_the_case_again(paused, capsys):
    from oqa.cli import main
    folder, task, runs = paused
    patch = session.patch_file(folder, "TC-SO-01")
    for wrong, why in (({"args": {"label": "Confirm"}}, "changes nothing"), ({"args": {"label": "Confirm", "confirm": True}}, "only locating")):
        home.write_json(patch, wrong)
        assert main(["dashboard", "done", task["id"]]) == 2 and why in capsys.readouterr().err
    home.write_json(patch, {"restart": True})
    assert main(["dashboard", "done", task["id"]]) == 0 and runs[0][-1] == "--resume"


def test_what_did_not_pass_is_reviewed_once_per_attempt(two_cases):
    from oqa.cli import main
    from oqa.run.engine import new_state
    folder = session.find(two_cases)
    ended = {"argv": ["run", two_cases], "exit": 10, "session": two_cases}
    home.write_json(folder / "run-state/TC-SO-01.json", {**new_state(), "status": "FAIL", "run_key": "1"})
    home.write_json(folder / "run-state/TC-SO-02.json", {**new_state(), "status": "PASS"})
    app.on_job_exit(ended)
    task = inbox.take_next()
    assert (task["type"], task["params"]["cases"]) == ("review", 1)
    assert main(["dashboard", "done", task["id"]]) == 0
    app.on_job_exit(ended)
    assert inbox.take_next() is None                                                                    # the agent already looked at this result
    home.write_json(folder / "run-state/TC-SO-01.json", {**new_state(), "status": "FAIL", "run_key": "2"})
    app.on_job_exit(ended)
    assert inbox.take_next()["type"] == "review"
