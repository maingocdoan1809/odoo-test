"""Plugin commands (skills/*), `session requeue`, and the dashboard's port fallback and session link."""
import json
import socket
from pathlib import Path

from oqa import analyze, cli, store, workspace
from oqa.web import server

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ("init", "run", "status", "rerun", "review", "knowledge", "dashboard")


def test_every_command_skill_has_front_matter_and_is_packaged():
    package = (ROOT / "bin" / "package_skill.py").read_text(encoding="utf-8")
    for name in COMMANDS:
        text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert text.startswith(f"---\nname: {name}\n") and "description:" in text.split("---")[1]
        assert f"skills/{name}/SKILL.md" in package
    main = (ROOT / "skills" / "odoo-test" / "SKILL.md").read_text(encoding="utf-8")
    assert all(f"/odoo-test:{name}" in main for name in COMMANDS)


def test_dashboard_falls_back_to_a_free_port_and_opens_the_session_link(monkeypatch):
    opened = []
    monkeypatch.setattr(server, "open_url", opened.append)
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen(1)
    try:
        srv, url = server.serve(taken.getsockname()[1], open_browser=True, query="?ws=w&session=S1")
        try:
            assert url != f"http://127.0.0.1:{taken.getsockname()[1]}/"
            assert opened == [url + "?ws=w&session=S1"]
        finally:
            srv.server_close()
    finally:
        taken.close()


def _session(tmp_path):
    workspace.save("w_rq", {"envs": {"main": {"url": "http://x", "db": "d"}}, "profiles": {"admin": {"login": "a"}}})
    sid = store.new_session("w_rq", str(tmp_path / "wb.xlsx"), {"profile": "admin", "mode": "coordinator"})
    store.add_cases(sid, [{"id": i, "sheet": "S", "row": n, "rows": [n], "title": i, "steps": "1. a", "expected": "b"}
                          for n, i in enumerate(("A", "B", "C", "D"), 2)])
    analyze.import_answer(sid, [{"id": i, "verdict": "ready", "screens": [], "profile": "admin", "under_test": [],
                                 "setup": [], "conflicts": [],
                                 "steps": [{"n": 1, "action": "a", "expected": "b",
                                            "oracle": {"source": "testcase", "ref": i, "quote": "b"}}]}
                                for i in ("A", "B", "C", "D")])
    return sid


def test_requeue_clears_old_results_and_parks_the_others(tmp_path, capsys):
    from oqa.run.context import case_dir
    sid = _session(tmp_path)
    store.update_case(sid, "A", status="DONE", verdict="PASS", result={"verdict": "PASS"})
    store.update_case(sid, "B", status="DONE", verdict="BLOCKED", result={"verdict": "BLOCKED", "error": "old"})
    store.update_case(sid, "C", status="STOPPED")
    store.update_case(sid, "D", status="DONE", verdict="FAIL", result={"verdict": "FAIL"})
    old = case_dir(sid, "B") / "retry2" / "live1" / "evidence" / "s01_001.png"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"png")

    assert cli.main(["session", "requeue", "--session", sid, "--ids", "B,ZZ"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["queued"] == ["B"] and out["parked"] == ["C"] and out["unknown_ids"] == ["ZZ"]
    b = store.case(sid, "B")
    assert b["status"] == "QUEUED" and b["verdict"] is None and not b["result"] and not old.exists()
    assert store.case(sid, "A")["verdict"] == "PASS" and store.case(sid, "D")["verdict"] == "FAIL"
    assert store.case(sid, "C")["status"] == "SKIPPED"
    assert analyze.require_confirmed is not None and store.session(sid)["phase"] != "DONE"

    assert cli.main(["session", "requeue", "--session", sid]) == 0          # no --ids: everything that is not PASS
    out = json.loads(capsys.readouterr().out)
    assert out["queued"] == ["B", "C", "D"] and store.case(sid, "A")["verdict"] == "PASS"
