from oqa import home
from oqa.dashboard import testcase_rows


def test_only_the_rows_the_steps_quote_are_read(tmp_path, monkeypatch, ready_home):
    monkeypatch.setattr(testcase_rows.session, "load", lambda sid: (None, None, {"source": {"file": "tc.xlsx"}, "cases": [
        {"id": "C1", "steps": [{"action_source": {"ref": "TC!B3:C3"}, "expected_source": {"ref": "TC!D4"}}]}]}))
    home.write_json(tmp_path / "session.json", {"workspace": "w", "analysis": "a-1"})
    cells = [{"ref": ref, "text": ref.lower()} for ref in ("A2", "A3", "D4:E4", "A5")]
    home.write_json(home.workspace_dir("w") / "analyses" / "a-1" / "cells.json", {"sheets": [{"name": "TC", "cells": cells}]})
    found = testcase_rows.rows(tmp_path, "C1")
    assert found["file"] == "tc.xlsx"
    assert [c["ref"] for c in found["sheets"][0]["cells"]] == ["A3", "D4:E4"]
