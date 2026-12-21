from oqa.web import server


def _ev(kind, at, **data):
    return {"kind": kind, "at": at, "data": data}


SESS = {"created": 1000.0, "phase": "DONE"}


def test_stages_split_analysis_review_and_run_and_total():
    events = [_ev("ready_for_review", 1130), _ev("confirmed", 1400), _ev("phase", 1410, phase="RUN"), _ev("phase", 1900, phase="DONE")]
    st = server._stages(SESS, events, {"seconds": 490, "active": False})
    assert (st["analysis"], st["review"], st["run"], st["total"], st["current"]) == (130, 270, 490, 900, None)


def test_a_stage_in_progress_runs_to_now_and_later_stages_are_absent(monkeypatch):
    monkeypatch.setattr(server, "time", lambda: 1500.0)
    st = server._stages({"created": 1000.0, "phase": "REVIEW"}, [_ev("ready_for_review", 1100)], None)
    assert (st["analysis"], st["review"], st["run"], st["current"]) == (100, 400, None, "review")
    early = server._stages({"created": 1000.0, "phase": "NEW"}, [], None)
    assert early["current"] == "analysis" and early["analysis"] == 500 and early["review"] is None


def test_the_last_plan_before_confirmation_starts_the_review():
    events = [_ev("ready_for_review", 1100), _ev("ready_for_review", 1200), _ev("confirmed", 1300)]
    assert server._stages({"created": 1000.0, "phase": "RUN"}, events, None)["review"] == 100
