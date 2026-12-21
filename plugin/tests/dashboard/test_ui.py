"""The built page in a real browser, against the real handler, with the sample workbook and the fake Odoo."""
import threading
from http.server import ThreadingHTTPServer

import pytest

from oqa import home, session
from oqa.dashboard import app, inbox
from make_workbook import sample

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
    page.set_input_files("input[type=file]", str(sample(tmp_path / "ban-hang.xlsx")))
    page.get_by_text("Chưa có agent. Trong Claude, Codex hoặc agy").wait_for()
    request = inbox.all_requests()[0]
    assert (request["type"], request["params"]["workspace"], request["params"]["name"]) == ("analyze", "rtd", "ban-hang.xlsx")
    assert request["params"]["file"].endswith("ban-hang.xlsx") and (home.root() / "uploads").is_dir()
    inbox.take_next()                                                                                  # an agent takes the request
    page.get_by_text("Agent sẵn sàng").first.wait_for()
    page.get_by_text("Agent đang phân tích testcase.").wait_for()


def test_an_analysis_a_session_and_a_finished_run_are_readable_on_their_pages(page, started, session_id, tmp_path):
    analysis_id, analysis = started
    page.goto(page.base + f"/w/rtd/a/{analysis_id}")
    page.get_by_text("Xác nhận báo giá").first.wait_for()
    assert page.get_by_text("1 sheet · 1 case").count() == 1
    page.get_by_role("button", name="Mở phiên " + session_id).wait_for()                                 # the analysis already has its session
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
