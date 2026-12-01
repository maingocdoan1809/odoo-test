import copy

import pytest

from oqa import step_review
from oqa.state import GateError


def test_review_covers_source_checks_and_coordinates_roles():
    source = {"steps": ["create", "read"], "expected": "saved\nvisible to reader"}
    item = {"steps": [{"n": 1}, {"n": 2}]}
    rows = [dict(n=n, target="request form", action=action, operation=action, data="same fixture key",
                 profile=role, checks=[check], completion=check, evidence="record header",
                 source_steps=[n], source_checks=[n]) for n, action, role, check in
            [(1, "save", "Author", "saved"), (2, "open", "Reader", "visible to reader")]]
    plan = {"step_reviews": rows}
    with pytest.raises(GateError, match="coordination"):
        step_review.validate(plan, item, source)
    plan["coordination"] = {"sessions": "A and B", "shared_record": "run key", "barrier": "B reads after A saves"}
    step_review.validate(plan, item, source)
    missing = copy.deepcopy(plan)
    missing["step_reviews"][1]["source_checks"] = []
    with pytest.raises(GateError, match="source_checks missing"):
        step_review.validate(missing, item, source)


def test_method_and_observed_are_independent_and_missing_image_is_a_gap(session, ws):
    from conftest import submit_reviewed
    from oqa import flow, operation_plans
    from test_evidence_replay import approved

    approved(session, ws)
    flow.step(session)
    lease = operation_plans.lease_of(session)
    case = lease["cases"][0]
    _, items = operation_plans.approved(session)
    plan = {"browser_steps": [s["action"] for s in items[case]["steps"]], "reason": "Inspect UI"}
    with pytest.raises(GateError, match="step_reviews"):
        operation_plans.submit(session, case, lease["token"], plan)
    submit_reviewed(session, case, lease["token"], plan)
    image = session.dir / "evidence" / "observed.png"
    image.parent.mkdir(exist_ok=True)
    image.write_bytes(b"image")
    observed = {"n": 1, "status": "FAIL", "actual": "Wrong value", "images": [{"annotated": "evidence/observed.png"}]}
    record = {"id": case, "attempts": [{"steps": [observed]}], "source": {"sheet": "Cases", "steps": []},
              "row": 2, "planned": [{"n": s["n"], "caption": s["action"]} for s in items[case]["steps"]], "reason": ""}
    result = step_review.coverage(session, [record])
    assert result["methods"] == result["steps"] and result["observed"] == 1
    image.unlink()
    assert step_review.coverage(session, [record])["observed"] == 0


def test_vietnamese_source_columns_and_coverage_in_the_report(tmp_path, ws):
    from conftest import make_workbook
    from openpyxl import load_workbook
    from oqa import intake, report
    from oqa.state import Session

    path = make_workbook(tmp_path / "coverage.xlsx", [("T1", "Kiểm tra tooltip", "User", "1. Mở form\n2. Rê chuột", "Tooltip", "English", "TC-01")],
                         header=("No", "Tiêu đề testcase", "Màn hình / Chức năng", "Các bước thực hiện", "Kết quả mong đợi", "Dữ liệu test", "TC ID"))
    doc = intake.build(path)
    case = doc["cases"][0]
    assert case["case_code"] == "TC-01" and case["id"] == "T1"
    assert (case["title"], case["steps"], case["screen"], case["test_data"]) == ("Kiểm tra tooltip", ["Mở form", "Rê chuột"], "User", "English")
    session = Session.create(ws["name"], path, doc)
    built = report.build(session, ws)
    assert built["coverage"]["steps"] == 2
    for filename in [built["main"], built["evidence_only"]]:
        with open(filename, "rb") as stream:
            book = load_workbook(stream, read_only=True)
            assert any("0/2" in str(value) for sheet in book for row in sheet.values for value in row)
            book.close()
