"""The built page in a real browser, against the real handler, with the sample workbook and the fake Odoo."""
import threading
from http.server import ThreadingHTTPServer

import pytest

from oqa import home, session
from oqa.dashboard import app, inbox
from oqa.run import prepared
from make_workbook import sample
from recipes import GOOD
from tests.test_recipe import write_recipe

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page(monkeypatch, ready_home):
    if not app.PAGE.is_file():
        pytest.skip("the dashboard page is not built (npm run build in plugin/dashboard-ui)")
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    port = server.server_port
    monkeypatch.setattr(app, "HOSTS", {f"127.0.0.1:{port}"})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch()
        tab = browser.new_page(viewport={"width": 1500, "height": 900})
        tab.set_default_timeout(8000)
        tab.base = f"http://127.0.0.1:{port}/#"
        yield tab
        browser.close()
    server.shutdown()
    server.server_close()


def test_upload_design_then_view_its_sources_and_the_case_conflict(page, started, tmp_path):
    from oqa.cli import main
    from oqa.testcase import bd_store
    from tests.testcase.test_bd import workbook, draft

    page.goto(page.base + "/w/rtd")
    with page.expect_file_chooser() as chooser:
        page.get_by_role("button", name="Tải file BD").click()
    chooser.value.set_files(str(workbook(tmp_path / "Sales.xlsx")))
    page.get_by_text("Đang phân tích Basic Design").wait_for()
    request = inbox.take_next()
    assert request["type"] == "bd" and request["skill"] == "odoo-test:bd"
    source = bd_store.status("rtd")[0]["path"]
    read = bd_store.read("rtd", source)
    entry = bd_store.submit("rtd", draft(read))
    bd_store.skip("rtd", read["key"], "History", "Change log")
    inbox.finish(request["id"], True, "Đã lưu một màn hình")
    page.get_by_role("button", name="Báo giá · Sales.xlsx / Sales").click()
    page.get_by_text("Ô gốc trong Excel").wait_for()
    page.get_by_text("Sales!C3", exact=True).wait_for()
    aid, data = started
    data["cases"][0].update(verdict="needs_info", questions=[{"text": "Khách nào?", "ref": "TC!B5", "quote": "TC-SO-01"}],
                            bd_refs=[{"page": entry["path"], "step": 2, "ref": "Sales!C3", "quote": "Phải có khách hàng",
                                      "conflict": "BD yêu cầu nhập khách hàng"}])
    target = tmp_path / "draft.json"
    home.write_json(target, data)
    assert main(["analyze", "submit", "--without-scripts", str(target), "--ws", "rtd"]) == 0
    page.goto(page.base + f"/w/rtd/a/{aid}")
    page.get_by_text("Xác nhận báo giá").first.click()
    page.get_by_text("BD yêu cầu nhập khách hàng", exact=True).wait_for()
    page.get_by_text("Sales.xlsx · Sales!C3", exact=False).wait_for()


def test_a_workspace_is_created_from_the_form_and_a_wrong_password_says_so(page, odoo):
    page.goto(page.base + "/new")
    for name, value in (("name", "rtd"), ("url", odoo.url), ("db", "demo"), ("login", "admin"), ("password", "wrong")):
        page.fill(f"input[name={name}]", value)
    page.get_by_role("button", name="Tạo và kiểm tra").click()
    page.get_by_text("refused").wait_for()
    assert home.root().joinpath("workspaces", "rtd").exists() is False
    page.fill("input[name=password]", "secret")
    page.get_by_role("button", name="Tạo và kiểm tra").click()
    page.get_by_role("heading", name="rtd").wait_for()
    assert (home.root() / "workspaces" / "rtd" / "workspace.json").is_file() and "secret" not in page.content()


def test_uploading_a_workbook_asks_the_agent_and_the_page_shows_when_an_agent_answers(page, odoo, tmp_path):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    page.get_by_text("Chưa có agent").first.wait_for()
    page.get_by_label("Sub-agent soạn script").select_option("3")
    page.set_input_files(".upload-card input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_text("gọi /odoo-test:dashboard để agent nhận việc").wait_for()
    request = inbox.all_requests()[0]
    assert (request["type"], request["params"]["workspace"], request["params"]["name"]) == ("analyze", "rtd", "ban-hang.xlsx")
    assert request["params"]["agents"] == "3"
    assert request["params"]["file"].endswith("ban-hang.xlsx") and (home.root() / "uploads").is_dir()
    inbox.take_next()                                                                                  # an agent takes the request
    page.get_by_text("Agent sẵn sàng").first.wait_for()
    page.get_by_text("Agent đang làm việc").wait_for()


def test_an_analysis_a_session_and_a_finished_run_are_readable_on_their_pages(page, started, session_id, tmp_path):
    analysis_id, analysis = started
    page.goto(page.base + f"/w/rtd/a/{analysis_id}")
    page.get_by_text("Xác nhận báo giá").first.wait_for()
    assert page.get_by_text("1 sheet · 1 case").count() == 1
    page.get_by_role("button", name="Run (1 case)").wait_for()                                             # its session has not run yet
    folder = session.find(session_id)
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "FAIL", "reason": "Expected Done, the screen shows Draft", "paused": None,
                    "steps": [{"n": 1, "action": "Mở", "expected": "Danh sách báo giá hiển thị", "actual": "visible", "status": "PASS", "shots": [], "commands": []},
                              {"n": 3, "action": "Nhấn Xác nhận", "expected": "Trạng thái là Đã xác nhận", "actual": "Draft", "status": "FAIL", "shots": [], "commands": []}]})
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "FAIL", "cursor": 3, "steps": {}, "paused": None})
    page.goto(page.base + f"/w/rtd/s/{session_id}/run")
    page.get_by_text("Phiên đã hoàn tất").wait_for()
    page.get_by_text("Expected Done, the screen shows Draft").wait_for()
    page.get_by_text("Draft", exact=True).first.wait_for()
    page.goto(page.base + f"/w/rtd/s/{session_id}/report")
    page.get_by_text("Tỷ lệ đạt 0%").wait_for()
    assert page.get_by_role("link").filter(has_text="Tải report.xlsx").get_attribute("href").endswith("report.xlsx")


def test_while_the_agent_analyses_the_input_is_hidden_and_its_steps_and_thoughts_show_live(page, odoo, tmp_path):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    page.get_by_text("Kéo file Excel vào đây").wait_for()
    page.set_input_files(".upload-card input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_role("heading", name="Đang phân tích testcase").wait_for()
    assert page.get_by_text("Kéo file Excel vào đây").count() == 0                                   # the input is gone while work runs
    assert page.get_by_role("progressbar").count() >= 1
    request = inbox.take_next()
    inbox.note(request["id"], "Đọc sheet TC (1 case)")
    inbox.note(request["id"], "E5:E7 gộp ô, ba dòng đánh số nên là ba bước", kind="thought")
    page.get_by_text("Đọc sheet TC (1 case)").wait_for()
    page.get_by_text("E5:E7 gộp ô, ba dòng đánh số nên là ba bước").wait_for()
    page.get_by_text("Suy nghĩ của agent").wait_for()
    inbox.note(request["id"], "Gửi analysis")
    inbox.finish(request["id"], True, "Đã lưu 1 case")                                              # no analysis id: the page has nowhere to go
    page.get_by_role("heading", name="Đã phân tích xong").wait_for()
    assert page.get_by_text("Kéo file Excel vào đây").count() == 0
    page.get_by_role("button", name="Phân tích file khác").click()
    page.get_by_text("Kéo file Excel vào đây").wait_for()                                           # a finished request no longer blocks the next upload


def test_opening_a_step_shows_the_picture_that_outlines_what_it_did(page, session_id):
    folder = session.find(session_id)
    (folder / "browser" / "evidence" / "TC-SO-01").mkdir(parents=True)
    shots = ["browser/evidence/s00_001.png", "browser/evidence/TC-SO-01/step-1-2.png", "browser/evidence/s01_002.png"]
    for shot in shots:
        (folder / shot).write_bytes(b"\x89PNG")
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "PASS", "reason": "", "paused": None, "steps": [
        {"n": 1, "action": "Mở", "expected": "", "actual": None, "status": "DONE", "shots": shots[:2], "commands": []},
        {"n": 3, "action": "Kiểm tra", "expected": "Đúng", "actual": "Đúng", "status": "PASS", "shots": shots[2:], "commands": []}]})
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "cursor": 3, "steps": {}, "paused": None})
    page.goto(page.base + f"/w/rtd/s/{session_id}/run")
    page.get_by_text("Bước 3 · khoanh đỏ").wait_for()                                                # a finished case opens on its last check
    page.locator(".case-columns").get_by_text("Bước 1", exact=True).first.click()
    page.get_by_text("Bước 1 · khoanh đỏ").wait_for()
    page.get_by_text("Bước 1. Mở").wait_for()                                                        # and says what the step is
    page.get_by_label("Về ảnh mới nhất").click()
    page.get_by_text("Bước 3 · khoanh đỏ").wait_for()
    page.get_by_label("Về ảnh đầu tiên").click()                                                     # from the last picture to the first in one click
    page.get_by_text("Bước 1 · khoanh đỏ").wait_for()
    page.get_by_text("1/3", exact=False).first.wait_for()
    assert page.get_by_label("Về ảnh đầu tiên").is_disabled()
    page.get_by_label("Phóng to ảnh").click()
    page.keyboard.press("End")
    page.get_by_text("3/3").last.wait_for()
    page.get_by_label("Ảnh đầu tiên", exact=True).click()
    page.get_by_role("dialog").get_by_text("1/3").wait_for()


def test_a_session_is_downloaded_and_then_deleted_from_the_storage_page(page, session_id):
    folder = session.find(session_id)
    step = {"n": 1, "action": "Mở", "expected": "Đúng", "actual": "Đúng", "status": "PASS", "shots": [], "commands": []}
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "title": "t", "status": "PASS", "reason": "", "paused": None, "steps": [step]})
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "reason": "", "cursor": 1, "steps": {"1": step}, "paused": None})
    page.goto(page.base + "/")
    page.get_by_role("button", name="Dung lượng").click()
    row = page.get_by_role("group", name=f"Phiên {session_id}")
    row.get_by_text("rtd", exact=True).wait_for()
    assert row.get_by_label(f"Xóa phiên {session_id}").is_disabled() and row.get_by_role("checkbox").is_disabled()
    with page.expect_download() as saved:
        row.get_by_label(f"Tải kết quả phiên {session_id}").click()
    assert saved.value.suggested_filename == f"ban-hang-{session_id}.xlsx"
    row.get_by_text("Tải lại").wait_for()                                                            # the user has the file: now it may go
    row.get_by_role("checkbox").check()
    page.get_by_role("button", name="Xóa 1 phiên").click()
    page.get_by_role("button", name="Hủy").click()
    assert folder.is_dir()
    row.get_by_label(f"Xóa phiên {session_id}").click()
    page.get_by_role("button", name="Xóa hẳn").click()
    page.get_by_text("Chưa có phiên nào.").wait_for()
    assert not folder.exists()


def test_the_chat_shows_what_the_ai_does_and_sends_it_a_message(page, session_id):
    inbox.note("", "Đang xem ảnh bước 3", kind="thought")
    page.goto(page.base + f"/w/rtd/s/{session_id}/run")
    page.get_by_role("button", name="AI đang làm: Đang xem ảnh bước 3").click()                       # the line on the progress card opens the chat
    chat = page.get_by_role("complementary", name="Chat với AI")
    chat.get_by_text("Đang xem ảnh bước 3").wait_for()
    chat.get_by_label("Nhắn cho AI").fill("Case này sao sai?")
    chat.get_by_label("Nhắn cho AI").press("Enter")
    chat.get_by_text("Case này sao sai?").wait_for()
    request = inbox.take_next()
    assert request["type"] == "chat" and session_id in request["params"]["about"] and "session" not in request["params"]
    inbox.note(request["id"], "So lại ảnh với kỳ vọng", kind="thought")
    chat.get_by_text("So lại ảnh với kỳ vọng").wait_for()
    chat.get_by_label("Đóng khung chat").click()
    inbox.finish(request["id"], True, "Do trùng 表示順")
    page.get_by_role("button", name="1 tin mới").click()
    chat.get_by_text("Do trùng 表示順").wait_for()


def test_a_failed_analysis_shows_the_reason_and_lets_the_user_try_again(page, odoo, tmp_path):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    page.set_input_files(".upload-card input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_role("heading", name="Đang phân tích testcase").wait_for()                            # the request exists now
    inbox.finish(inbox.take_next()["id"], False, "File không có sheet nào đọc được")
    page.get_by_role("heading", name="Không phân tích được").wait_for()
    page.get_by_text("Thất bại").first.wait_for()
    page.get_by_text("File không có sheet nào đọc được").wait_for()
    page.get_by_role("button", name="Phân tích file khác").click()
    page.get_by_text("Kéo file Excel vào đây").wait_for()


def current(page):
    return page.evaluate("location.hash")


def test_a_finished_analysis_moves_the_page_to_the_analyze_step(page, started, session_id, ready_home, tmp_path):
    analysis_id, _ = started                                                                          # session_id stored this analysis
    page.goto(page.base + "/w/rtd")
    page.set_input_files(".upload-card input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_role("heading", name="Đang phân tích testcase").wait_for()
    inbox.finish(inbox.take_next()["id"], True, "Đã lưu", {"analysis": analysis_id})
    page.wait_for_function("hash => location.hash === hash", arg=f"#/w/rtd/a/{analysis_id}")
    page.get_by_text("Xác nhận báo giá").first.wait_for()


def test_live_analysis_shows_cases_and_keeps_skip_draft_until_submission(page, started, tmp_path):
    from oqa.cli import main
    _, analysis = started
    page.goto(page.base + "/w/rtd")
    page.set_input_files(".upload-card input[type=file]", str(tmp_path / "ban-hang.xlsx"))
    page.get_by_role("heading", name="Đang phân tích testcase").wait_for()
    request = inbox.take_next()
    source = request["params"]["file"]
    assert main(["analyze", "read", source, "--ws", "rtd"]) == 0
    analysis["id"] = inbox.load(request["id"])["params"]["analysis"]
    analysis["source"]["file"] = home.read_json(home.workspace_dir("rtd") / "analyses" / analysis["id"] / "cells.json")["file"]
    draft = tmp_path / "progress.json"
    home.write_json(draft, analysis)
    assert main(["analyze", "progress", str(draft), "--ws", "rtd", "--total", "2"]) == 0
    page.get_by_text("Đã phân tích 1/2 case").wait_for()
    assert page.get_by_role("button", name="Run (1 case)").is_disabled()
    page.get_by_role("button", name="Bỏ qua TC-SO-01").click()
    send = page.get_by_role("button", name="Gửi yêu cầu cho AI")
    assert send.is_disabled()
    analysis["cases"].append({**analysis["cases"][0], "id": "TC-SO-02"})
    home.write_json(draft, analysis)
    assert main(["analyze", "submit", "--without-scripts", str(draft), "--ws", "rtd"]) == 0
    page.get_by_text("Đã phân tích 1/2 case").wait_for(state="hidden")
    page.get_by_text("TC-SO-02").first.wait_for()
    assert send.is_enabled()
    page.get_by_role("button", name="Bỏ qua", exact=True).click()
    assert page.get_by_role("button", name="Không bỏ qua TC-SO-01").is_visible()
    assert page.get_by_text("TC-SO-02").count() == 0


def test_run_follows_the_running_case_between_commands_and_returns_in_one_click(page, two_cases, monkeypatch):
    from oqa.dashboard import jobs
    monkeypatch.setattr(jobs, "running_for", lambda sid: {"id": "job", "status": "running"})
    folder = session.find(two_cases)
    home.write_json(folder / "results/TC-SO-02.json", {"id": "TC-SO-02", "status": "PAUSED", "steps": []})
    home.write_json(folder / "run-state/TC-SO-02.json", {"status": "RUNNING", "steps": {}, "cursor": 0})
    page.goto(page.base + f"/w/rtd/s/{two_cases}/run")
    detail = page.locator(".run-detail")
    detail.get_by_text("TC-SO-02", exact=True).wait_for()
    detail.get_by_text("Đang chạy", exact=True).wait_for()
    assert detail.bounding_box()["y"] < 720                              # the running case is on the first screen, beside the list
    page.locator(".rail-tools").get_by_text("Chưa chạy").click()
    assert page.locator(".rail-case").count() == 1
    page.locator(".rail-case").click()
    detail.get_by_text("TC-SO-01", exact=True).wait_for()
    page.get_by_role("button", name="Về case đang chạy").click()
    detail.get_by_text("TC-SO-02", exact=True).wait_for()
    assert page.locator(".rail-case").count() == 2
    home.write_json(folder / "run-state/TC-SO-02.json", {"status": "PASS", "cursor": 1})
    home.write_json(folder / "results/TC-SO-02.json", {"id": "TC-SO-02", "status": "PASS", "steps": []})
    home.write_json(folder / "run-state/TC-SO-01.json", {"status": "RUNNING", "steps": {}, "cursor": 0})
    detail.get_by_text("TC-SO-01", exact=True).wait_for()
    page.locator(".rail-tools").get_by_text("Đã chạy").click()
    assert page.locator(".rail-case").count() == 1
    assert "TC-SO-02" in page.locator(".rail-case").inner_text()


def test_run_on_the_analysis_opens_the_session_starts_it_and_a_finished_run_goes_to_the_report(page, started, tmp_path, monkeypatch):
    from oqa.cli import main
    from oqa.dashboard import jobs
    analysis_id, analysis = started
    home.write_json(tmp_path / "final.json", analysis)
    assert main(["analyze", "submit", "--without-scripts", str(tmp_path / "final.json"), "--ws", "rtd"]) == 0
    ran = []
    monkeypatch.setattr(jobs, "run", lambda argv, *a, **kw: ran.append(argv) or {"id": "job"})
    page.goto(page.base + f"/w/rtd/a/{analysis_id}")
    page.get_by_label("Ẩn cửa sổ browser").check()
    page.get_by_role("button", name="Run (1 case)").click()
    page.wait_for_function("() => location.hash.endsWith('/run')")
    sid = current(page).split("/s/")[1].split("/")[0]
    folder = session.find(sid)
    assert ran == [["run", sid, "--no-live", "--wait-ai", "--headless"]] and session.confirmed(folder) == ["TC-SO-01"] and inbox.all_requests() == []
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PAUSED", "cursor": 2, "steps": {}, "paused": {"case": "TC-SO-01", "command": "c3"}})
    page.get_by_text("Tạm dừng ở TC-SO-01 · c3").wait_for()
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "cursor": 4, "steps": {}, "paused": None})
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "PASS", "reason": "", "steps": [], "paused": None})
    page.wait_for_function("hash => location.hash === hash", arg=f"#/w/rtd/s/{sid}/report")


def test_opening_the_page_on_old_results_does_not_jump_anywhere(page, started, ready_home):
    analysis_id, _ = started
    done = inbox.create("analyze", {"workspace": "rtd", "file": "/x.xlsx"})
    inbox.take_next()
    inbox.finish(done["id"], True, "old", {"analysis": analysis_id})
    page.goto(page.base + "/w/rtd")
    page.wait_for_timeout(3500)
    assert current(page) == "#/w/rtd"


@pytest.fixture
def open_question(started, session_id, tmp_path):
    """The sample analysis with its only case waiting for an answer."""
    import json
    from oqa.cli import main
    analysis_id, analysis = started
    analysis["cases"][0].update(verdict="needs_info", questions=[{"ref": "TC!B5", "quote": "TC-SO-01", "text": "Dữ liệu mẫu là gì?"}])
    draft = tmp_path / "again.json"
    draft.write_text(json.dumps(analysis, ensure_ascii=False), encoding="utf-8")
    assert main(["analyze", "submit", "--without-scripts", str(draft), "--ws", "rtd"]) == 0
    return analysis_id


def test_skipping_a_case_only_saves_state_and_one_button_sends_skips_and_answers_together(page, open_question):
    from oqa.testcase import store
    page.goto(page.base + f"/w/rtd/a/{open_question}")
    box = page.get_by_label("Trả lời TC-SO-01: Dữ liệu mẫu là gì?")
    box.wait_for()
    send = page.get_by_role("button", name="Gửi yêu cầu cho AI")
    assert send.is_disabled()                                                                            # nothing decided yet
    box.fill("Khách hàng Azure Interior")
    send.wait_for()
    page.get_by_role("button", name="Gửi yêu cầu cho AI (0 bỏ qua · 1 trả lời)").wait_for()
    page.get_by_text("TC-SO-01").first.click()                                                           # open the case row
    page.get_by_role("button", name="Bỏ qua TC-SO-01").click()
    page.get_by_text("Sẽ bỏ qua").wait_for()
    assert store.skipped("rtd", open_question) == [] and inbox.all_requests() == []                      # a click saves no request, only the page state
    assert page.get_by_label("Trả lời TC-SO-01: Dữ liệu mẫu là gì?").count() == 0                         # a skipped case needs no answer
    page.get_by_role("button", name="Không bỏ qua TC-SO-01").click()
    box = page.get_by_label("Trả lời TC-SO-01: Dữ liệu mẫu là gì?")
    box.wait_for()
    assert box.input_value() == "Khách hàng Azure Interior"                                              # the draft survived
    page.get_by_role("button", name="Gửi yêu cầu cho AI (0 bỏ qua · 1 trả lời)").click()
    page.get_by_role("heading", name="Đang phân tích lại theo câu trả lời").wait_for()
    request = inbox.all_requests()[0]
    assert (request["type"], request["params"]["answers"], request["params"]["skipped"]) == ("answer", 1, 0)
    assert store.answers("rtd", open_question)[0]["answer"] == "Khách hàng Azure Interior"


def test_skipped_cases_go_to_the_agent_with_the_send_button(page, open_question):
    from oqa.testcase import store
    page.goto(page.base + f"/w/rtd/a/{open_question}")
    page.get_by_text("TC-SO-01").first.click()
    page.get_by_role("button", name="Bỏ qua TC-SO-01").click()
    page.get_by_role("button", name="Gửi yêu cầu cho AI (1 bỏ qua · 0 trả lời)").click()
    page.get_by_role("heading", name="Đang phân tích lại theo câu trả lời").wait_for()
    assert store.skipped("rtd", open_question) == ["TC-SO-01"] and inbox.all_requests()[0]["params"]["skipped"] == 1


def test_no_script_still_has_a_run_button_and_an_ai_handoff(page, session_id):
    folder = session.find(session_id)
    session.confirm(folder, ["TC-SO-01"])
    page.goto(page.base + f"/w/rtd/s/{session_id}/run")
    button = page.get_by_role("button", name="Chạy test", exact=True)
    button.wait_for()
    assert button.is_enabled()
    home.write_json(folder / "run-state/TC-SO-01.json", {"status": "PAUSED", "steps": {}, "paused": {
        "case": "TC-SO-01", "command": "drive", "mode": "drive", "error": "waiting"}})
    page.get_by_text("AI điều khiển · TC-SO-01").wait_for()


def test_a_partial_run_says_what_is_not_tested(page, two_cases):
    folder = session.find(two_cases)
    home.write_json(folder / "run-state" / "TC-SO-01.json", {"status": "PASS", "cursor": 4, "steps": {}, "paused": None})
    home.write_json(folder / "results" / "TC-SO-01.json", {"id": "TC-SO-01", "status": "PASS", "reason": "", "steps": [], "paused": None})
    page.goto(page.base + f"/w/rtd/s/{two_cases}/run")
    page.get_by_text("Đã chạy 1/2 case, còn 1 chưa test").wait_for()                                   # not "Phiên đã hoàn tất"
    assert page.get_by_text("Phiên đã hoàn tất").count() == 0
    assert page.get_by_role("button", name="Chạy tiếp 1 case").is_enabled()
    page.goto(page.base + f"/w/rtd/s/{two_cases}/report")
    page.get_by_text("Còn 1 case chưa test").wait_for()
    page.get_by_text("Tỷ lệ đạt 50%").wait_for()                                                         # over all ready cases, not only the ones that ran


def test_accounts_are_listed_added_edited_and_removed(page, odoo):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    card = page.locator(".accounts-card")
    card.get_by_role("button", name="Tài khoản", exact=True).click()
    page.fill("input[name=profile]", "english")
    page.fill("input[name=login]", "admin")
    page.fill("input[name=password]", "wrong")
    card.get_by_role("button", name="Lưu tài khoản").click()
    card.get_by_text("refused").wait_for()
    assert list(workspace.load("rtd")["profiles"]) == ["admin"]
    page.fill("input[name=password]", "secret")
    card.get_by_role("button", name="Lưu tài khoản").click()
    card.get_by_text("2 tài khoản").wait_for()
    assert card.locator(".account-row").count() == 2 and "secret" not in page.content()
    card.get_by_role("button", name="Sửa tài khoản english").click()
    card.get_by_role("button", name="Lưu tài khoản").click()                                            # an empty password keeps the saved one
    card.get_by_role("button", name="Xóa tài khoản english").click()
    card.get_by_role("button", name="Xóa thật").click()
    card.get_by_text("1 tài khoản").wait_for()
    assert list(workspace.load("rtd")["profiles"]) == ["admin"] and card.get_by_text("Xóa", exact=True).count() == 0


def test_the_connection_is_edited_with_the_saved_account(page, odoo):
    from oqa import workspace
    workspace.create("rtd", odoo.url, "demo", "admin", "secret")
    page.goto(page.base + "/w/rtd")
    page.get_by_role("button", name="Sửa", exact=True).click()
    page.fill("input[name=url]", "http://127.0.0.1:9")
    page.get_by_role("button", name="Lưu", exact=True).click()
    page.locator(".connection-form .MuiAlert-root").wait_for()
    assert workspace.load("rtd")["envs"]["main"]["url"] == odoo.url
    page.fill("input[name=url]", odoo.url)
    page.get_by_role("button", name="Lưu", exact=True).click()
    page.locator(".connection-values").wait_for()


def test_design_files_are_shown_ten_at_a_time_and_can_be_searched(page, started, monkeypatch):
    from oqa.testcase import bd_context
    files = [{"path": f"/bd/File{n:02}.xlsx", "state": "new", "pending": []} for n in range(1, 24)]
    monkeypatch.setattr(bd_context, "context", lambda ws: {"pages": [], "pending": files})
    page.goto(page.base + "/w/rtd")
    card = page.locator(".design-card")
    card.get_by_text("1–10 / 23").wait_for()
    assert card.locator(".design-row").count() == 10
    card.get_by_role("button", name="Go to page 3").click()
    card.get_by_text("21–23 / 23").wait_for()
    assert card.locator(".design-row").count() == 3
    card.get_by_label("Tìm màn hình hoặc file BD").fill("file07")
    card.get_by_text("File07.xlsx", exact=True).wait_for()
    assert card.locator(".design-row").count() == 1


def test_the_totals_keep_a_gap_from_the_progress_card_above(page, started, tmp_path):
    from oqa.cli import main
    analysis_id, analysis = started
    home.write_json(tmp_path / "part.json", analysis)
    assert main(["analyze", "progress", str(tmp_path / "part.json"), "--ws", "rtd", "--total", "2"]) == 0
    page.goto(page.base + f"/w/rtd/a/{analysis_id}")
    page.get_by_text("Đã phân tích 1/2 case").wait_for()
    card, totals = page.locator(".product-card").first.bounding_box(), page.locator(".totals").bounding_box()
    assert totals["y"] - (card["y"] + card["height"]) >= 12


def test_typing_an_answer_draws_only_its_box_and_nothing_typed_is_lost(page, open_question):
    page.goto(page.base + f"/w/rtd/a/{open_question}")
    box = page.get_by_label("Trả lời TC-SO-01: Dữ liệu mẫu là gì?")
    box.click()
    heading = page.locator(".heading-actions")
    page.evaluate("""() => {window.drawn = 0;
      new MutationObserver(all => {window.drawn += all.length}).observe(document.querySelector('.heading-actions'), {subtree: true, childList: true, characterData: true, attributes: true})}""")
    page.keyboard.type("Azure", delay=20)
    assert box.input_value() == "Azure" and page.evaluate("window.drawn") == 0                          # the page has not heard of it yet
    heading.get_by_text("1 trả lời").wait_for()
    page.keyboard.type(" Interior")
    page.locator("h1, h2").first.click()                                                                # leaving the box tells the page at once
    page.reload()
    page.get_by_role("button", name="Gửi yêu cầu cho AI (0 bỏ qua · 1 trả lời)").wait_for()
    assert box.input_value() == "Azure Interior"


def test_the_report_shows_the_data_a_case_was_given(page, two_cases):
    folder, _, _ = session.load(two_cases)
    result = {"id": "TC-SO-01", "title": "", "status": "PASS", "reason": "", "steps": [], "ai_judged": [], "paused": None}
    home.write_json(folder / "results" / "TC-SO-01.json", result)
    home.write_json(session.state_file(folder, "TC-SO-01"), {"status": "PASS", "reason": "", "steps": {}, "paused": None})
    data = {"change": [{"model": "ir.config_parameter", "domain": [], "values": {"value": "10"}}], "records": [{"id": "a", "model": "task", "count": 9}]}
    found = {"change": [{"count": 1, "stored": [{"id": 5, "name": "limit", "values": {"value": "10"}, "before": {"value": "17"}}]}],
             "records": [{"count": 9, "stored": [{"id": 7, "name": "R0", "values": {}}]}]}
    prepared.loaded(folder, "TC-SO-01", "s", prepared.log_of(data, found))
    prepared.checked(folder, "TC-SO-01", "changed", ["task 7 stage: 'a' -> 'b'"])
    prepared.taken_back(folder, ["task 7"], "s")
    page.goto(page.base + f"/w/rtd/s/{two_cases}/report")
    page.locator(".result-row summary").first.click()
    page.get_by_text("Dữ liệu chuẩn bị").click()
    for text in ("Cần 9 task", "value: 17 → 10", "#7 R0", "Hiện 1 bản ghi đầu", "Dữ liệu đã đổi trong lúc case chạy", "task 7 stage", "Chưa thu hồi được: task 7"):
        page.get_by_text(text).wait_for()
