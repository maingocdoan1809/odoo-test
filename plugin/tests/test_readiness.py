"""Environment readiness gate and the mandatory judgement of every FAIL."""
import pytest

from oqa import OqaError, store, workspace
from oqa.run import batch, gates, readiness
from tests.conftest import _session


def _ws(profiles, pgadmin=None):
    data = {"envs": {"main": {"url": "http://x", "db": "d"}}, "profiles": profiles}
    if pgadmin:
        data["pgadmin"] = {"main": pgadmin}
    workspace.save("w", data)


def _case(sid, **analysis):
    store.update_case(sid, "C1", analysis={"steps": [{"n": 1, "action": "a", "expected": "e"}], "profile": "admin", **analysis})


def test_missing_profile_blocks_until_user_waives(tmp_path):
    sid = _session(tmp_path)
    _ws({"admin": {"login": "a"}})
    workspace.set_secret(workspace.secret_key("w", "main", "admin"), "pw")
    _case(sid, profile="system_manager")
    left = readiness.unresolved(sid)
    assert [i["id"] for i in left] == ["profile:system_manager"]
    with pytest.raises(OqaError, match="Gate blocked \\(environment\\).*profile:system_manager"):
        readiness.require(sid)
    with pytest.raises(OqaError, match="needs what the user said"):
        readiness.waive(sid, "profile:system_manager", "  ")
    readiness.waive(sid, "profile:system_manager", "ok, chạy bằng admin")
    assert readiness.unresolved(sid) == []
    readiness.require(sid)


def test_profile_without_saved_password_is_missing(tmp_path):
    sid = _session(tmp_path)
    _ws({"admin": {"login": "a"}})
    _case(sid)
    assert readiness.unresolved(sid)[0]["detail"].endswith("has no saved password on main")
    workspace.set_secret(workspace.secret_key("w", "main", "admin"), "pw")
    assert readiness.unresolved(sid) == []


def test_pgadmin_needed_only_when_a_case_reads_the_database(tmp_path):
    sid = _session(tmp_path)
    _ws({"admin": {"login": "a"}}, pgadmin={"url": "http://pg"})
    workspace.set_secret(workspace.secret_key("w", "main", "admin"), "pw")
    _case(sid)
    assert readiness.unresolved(sid, reachable=lambda url: False) == []
    store.update_case(sid, "C1", raw={"steps": "1. Kiểm tra DB: SELECT x FROM t", "expected": "e", "precondition": ""})
    down = readiness.unresolved(sid, reachable=lambda url: False)
    assert down[0]["id"] == "pgadmin" and "does not answer" in down[0]["detail"]
    assert readiness.unresolved(sid, reachable=lambda url: True) == []


def test_clock_requirement_needs_the_user(tmp_path):
    sid = _session(tmp_path)
    _ws({"admin": {"login": "a"}})
    workspace.set_secret(workspace.secret_key("w", "main", "admin"), "pw")
    _case(sid)
    store.update_case(sid, "C1", raw={"precondition": "Hôm nay là thứ Tư, 08:00 JST", "steps": "1. x", "expected": "e"})
    assert [i["id"] for i in readiness.unresolved(sid)] == ["clock"]


def test_batch_gate_runs_environment_check_first(tmp_path):
    sid = _session(tmp_path)
    _ws({"admin": {"login": "a"}})
    _case(sid, profile="system_manager")
    with pytest.raises(OqaError, match="Gate blocked \\(environment\\)"):
        gates.require_ready(sid)


def _fail(sid):
    store.update_case(sid, "C1", status="DONE", verdict="FAIL", result={"verdict": "FAIL", "error": "Field x: expected 1, got 2", "triage": {"status": "pending"}})


def test_fail_is_not_a_result_until_judged(tmp_path):
    sid = _session(tmp_path)
    _fail(sid)
    assert batch.pending_triage(sid) == {"C1": "Field x: expected 1, got 2"}
    assert batch.summary(sid)["pending_triage"]
    assert batch.finish_if_ready(sid) is False
    with pytest.raises(OqaError, match="needs a note"):
        batch.settle_triage(sid, "C1", "product", " ", "bd")
    with pytest.raises(OqaError, match="--bd-ref"):
        batch.settle_triage(sid, "C1", "product", "screen shows 2, text says 1")
    assert batch.settle_triage(sid, "C1", "product", "screen shows 2, text says 1", "D0079 sheet 3 row 55") is True
    assert store.case(sid, "C1")["verdict"] == "FAIL" and not batch.pending_triage(sid)


def test_script_judgement_turns_fail_into_repairable_block(tmp_path):
    sid = _session(tmp_path)
    _fail(sid)
    batch.settle_triage(sid, "C1", "script", "the script searched another key than the one it created")
    case = store.case(sid, "C1")
    assert case["verdict"] == "BLOCKED" and case["result"]["error_class"] == "SCRIPT"
    assert not batch.pending_triage(sid)


def test_dashboard_state_shows_both_gates_and_waiving_needs_a_reason(tmp_path):
    from oqa.web import server
    sid = _session(tmp_path)
    _ws({"admin": {"login": "a"}})
    workspace.set_secret(workspace.secret_key("w", "main", "admin"), "pw")
    _case(sid, profile="system_manager")
    _fail(sid)
    state = server.state(sid)
    assert state["env_gate"]["unresolved"] == ["profile:system_manager"]
    assert list(state["pending_triage"]) == ["C1"]
    with pytest.raises(OqaError, match="Gate blocked \\(environment\\)"):
        server._guard_environment(sid)
    readiness.waive(sid, "profile:system_manager", "Xác nhận trên dashboard: chạy bằng admin")
    server._guard_environment(sid)
    item = server.state(sid)["env_gate"]["items"][0]
    assert item["waived"] is True and server.state(sid)["env_gate"]["unresolved"] == []
