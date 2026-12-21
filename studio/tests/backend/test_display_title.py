from oqa_studio.sessions.projections import TITLE_MAX, display_title


def test_short_title_is_unchanged():
    assert display_title("Tìm kiếm có dữ liệu") == "Tìm kiếm có dữ liệu"


def test_row_number_line_is_dropped_and_lines_are_joined():
    assert display_title("44\n1. Chon 1 record\n2. Click [アクション]") == "1. Chon 1 record 2. Click [アクション]"


def test_long_title_is_cut_to_the_limit():
    shown = display_title("x" * 400)
    assert len(shown) == TITLE_MAX and shown.endswith("…")


def test_proposal_names_a_case_without_a_title_and_keeps_a_title_from_the_file():
    from oqa_studio.api.schemas import AnalysisEnvelope
    from oqa_studio.sessions.drafts import proposal_operations

    analysis = {"profile": "qa", "lang": "en_US", "verdict": "ready", "screens": [], "steps": [
        {"n": 1, "action": "Open", "expected": "Done", "oracle": {"source": "testcase", "ref": "S!A1", "quote": "Done"}}]}
    envelope = AnalysisEnvelope.model_validate({"sessionId": "s", "baseRevision": 1, "workbookRevisionId": "w",
        "operation": "initial_analysis", "cases": [
            {"title": "Xác nhận đơn hàng", "analysis": {**analysis, "id": "A"}},
            {"title": "Tên AI", "analysis": {**analysis, "id": "B"}}]})
    ops = {cid: changes for cid, _, changes in proposal_operations(envelope, {"A": {"title": ""}, "B": {"title": "Tên trong file"}})}
    assert ops["A"]["title"] == "Xác nhận đơn hàng"
    assert "title" not in ops["B"]


def test_a_step_holding_several_numbered_lines_is_rejected():
    import pytest
    from oqa_studio.api.schemas import AnalysisEnvelope
    from oqa_studio.sessions.drafts import check_steps_split

    def envelope(action):
        return AnalysisEnvelope.model_validate({"sessionId": "s", "baseRevision": 1, "workbookRevisionId": "w",
            "operation": "initial_analysis", "cases": [{"title": "T", "analysis": {
                "id": "A", "profile": "qa", "lang": "en_US", "verdict": "ready", "screens": [], "steps": [
                    {"n": 1, "action": action, "expected": "x",
                     "oracle": {"source": "testcase", "ref": "S!A1", "quote": "x"}}]}}]})

    check_steps_split(envelope("1. Nhấn phím tab\n(Note: tiếp tục tab khi đã đi hết)"))
    with pytest.raises(ValueError, match="3 numbered lines"):
        check_steps_split(envelope("1. Đăng nhập\n2. Chọn menu\n3. Click [問い合わせ種別]"))
