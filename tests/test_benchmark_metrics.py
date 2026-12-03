from bin.benchmark_metrics import summarize


def test_benchmark_times_include_parallel_batches_once_and_exclude_review():
    def event(rowid, at, kind, case_id=None, **data):
        return {"rowid": rowid, "at": at, "kind": kind, "case_id": case_id, "data": data}

    events = [
        event(1, 0, "session_created"),
        event(2, 28, "agent_call", role="analyze", seconds=28, batch=["QA-01"]),
        event(3, 30, "agent_call", role="analyze", seconds=30, batch=["QA-02"]),
        event(4, 31, "ready_for_review"),
        event(5, 601, "confirmed"),
        event(6, 602, "phase", phase="RUN"),
        event(7, 900, "case_done", "QA-01", verdict="PASS", seconds=298),
        event(8, 930, "replay", "QA-01", status="PASS", seconds=19),
        event(9, 950, "case_done", "QA-02", verdict="FAIL", seconds=348),
        event(10, 951, "phase", phase="REPORT"),
        event(11, 955, "report"),
        event(12, 960, "phase", phase="DONE"),
        event(13, 960, "case_done", "QA-02", verdict="PASS", seconds=8),
    ]
    cases = [{"id": "QA-01"}, {"id": "QA-02"}]
    results = summarize({"id": "benchmark", "ws": "rtd", "phase": "DONE"}, events, cases)
    assert results["active_seconds"] == 390
    assert results["review_wait_seconds"] == 570
    assert results["parallel_execution_and_replay_seconds"] == 349
    assert results["report_seconds"] == 4
    assert results["target_met"]
    assert not results["all_cases_verified"]
    assert results["verified_with_replay"] == 1
    assert results["verdict_counts"] == {"PASS": 1, "FAIL": 1}
