"""result.json and the report cover the session, also when a run covers one case."""
import signal

import pytest

from oqa import home, session
from oqa.cli import main
from oqa.run import session_run
from tests.run.test_run import fake_browser, ok, side_by_side  # noqa: F401 - fixtures


def test_running_one_case_again_keeps_the_others_in_the_result(side_by_side):
    sid, folder, prepare = side_by_side
    prepare({"expect": ok(actual="x")})
    assert main(["run", sid, "--no-live", "--parallel", "1"]) == 0
    assert main(["run", sid, "--no-live", "--case", "TC-SO-02", "--rerun"]) == 0
    result = home.read_json(folder / "result.json")
    assert [c["id"] for c in result["cases"]] == ["TC-SO-01", "TC-SO-02"] and result["summary"]["PASS"] == 2


def test_a_case_nobody_finished_is_not_reported_and_a_paused_one_is(two_cases):
    folder, _, analysis = session.load(two_cases)
    state = {"status": "RUNNING", "reason": "", "steps": {}, "paused": None}
    home.write_json(session.state_file(folder, "TC-SO-01"), state)
    assert session_run.whole_session(folder, analysis, {}) == []
    home.write_json(session.state_file(folder, "TC-SO-01"), {**state, "status": "PAUSED"})
    assert [r["status"] for r in session_run.whole_session(folder, analysis, {})] == ["PAUSED"]
    session.confirm(folder, ["TC-SO-02"])                                                                # taken out of the test
    assert session_run.whole_session(folder, analysis, {}) == []


def test_a_kill_ends_the_run_like_ctrl_c_and_leaves_the_clean_up_alone():
    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(KeyboardInterrupt):
        with session_run._ended_like_ctrl_c() as undisturbed:
            try:
                signal.raise_signal(signal.SIGTERM)
            finally:
                undisturbed()
                signal.raise_signal(signal.SIGTERM)                      # a second one does not stop what is being put back
    assert signal.getsignal(signal.SIGTERM) is before
