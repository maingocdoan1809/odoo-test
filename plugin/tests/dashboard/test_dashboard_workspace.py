"""Dashboard: workspace configuration API and browser form tests."""
import json
import threading
import time
from http.client import HTTPConnection

from oqa import workspace
from oqa.web import server
from tests.forms.test_form_browser import page  # noqa: F401  (real browser fixture)


def _serve():
    srv, url = server.serve(0, open_browser=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, url


def test_workspace_api_saves_config_and_reports_saved_secrets_without_exposing_values(tmp_path):
    srv, _ = _serve()
    conn = HTTPConnection("127.0.0.1", srv.server_port, timeout=4)
    try:
        # Invalid workspace name is rejected.
        conn.request("POST", "/api/workspace", body=json.dumps({"name": "../bad", "data": {}}))
        resp = conn.getresponse()
        assert resp.status == 400
        resp.read()

        payload = {
            "name": "demo_ws",
            "data": {
                "envs": {"main": {"url": "http://127.0.0.1:8069", "db": "odoo_demo"}},
                "profiles": {"admin": {"login": "admin"}},
                "workers": 4,
                "lang": "vi",
                "test_prefix": "QA_",
                "source_dir": "/opt/odoo",
                "pgadmin": {"main": {"url": "http://127.0.0.1:5050", "login": "pg@local", "server": "Local"}},
                "bd_roots": ["/docs/bd"],
            },
            "passwords": {"main/admin": "s3cr3t", "main/pgadmin": "pgpass"},
        }
        conn.request("POST", "/api/workspace", body=json.dumps(payload))
        resp = conn.getresponse()
        saved = json.loads(resp.read())
        assert resp.status == 200
        assert saved["name"] == "demo_ws"
        assert saved["workers"] == 4
        assert saved["saved_secrets"] == ["main/admin", "main/pgadmin"]
        assert "s3cr3t" not in json.dumps(saved)
        assert workspace.get_secret("demo_ws/main/admin") == "s3cr3t"
        assert workspace.get_secret("demo_ws/main/pgadmin") == "pgpass"

        conn.request("GET", "/api/workspaces")
        resp = conn.getresponse()
        listed = json.loads(resp.read())
        assert resp.status == 200
        assert len(listed) == 1
        assert listed[0]["saved_secrets"] == ["main/admin", "main/pgadmin"]
        assert "s3cr3t" not in json.dumps(listed)
    finally:
        conn.close()
        srv.shutdown()


def test_workspace_config_ui_creates_and_edits_workspace(tmp_path, page):
    srv, url = _serve()
    try:
        dialogs = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        page.goto(url)

        # Switch to Workspace Config view
        page.get_by_role("button", name="Cấu hình Workspace").first.click()
        page.get_by_label("Tên workspace").fill("proj_alpha")
        page.get_by_label("URL Odoo").fill("http://127.0.0.1:8069")
        page.get_by_label("Tên Database", exact=True).fill("alpha_db")
        page.get_by_label("Tài khoản đăng nhập mặc định").fill("admin_alpha")

        # Password field + show/hide toggle
        pw_input = page.locator("#ws-ppw-0-0")
        pw_input.fill("pw_secret_123")
        page.locator('[data-toggle-pw="ws-ppw-0-0"]').click()
        assert pw_input.get_attribute("type") == "text"
        page.locator('[data-toggle-pw="ws-ppw-0-0"]').click()
        assert pw_input.get_attribute("type") == "password"

        # Save workspace
        page.get_by_role("button", name="Lưu cấu hình").click()
        page.locator("#toast").wait_for(state="visible", timeout=5000)

        ws = workspace.load("proj_alpha")
        assert ws["envs"]["main"] == {"url": "http://127.0.0.1:8069", "db": "alpha_db"}
        assert ws["profiles"]["admin"]["login"] == "admin_alpha"
        assert workspace.get_secret("proj_alpha/main/admin") == "pw_secret_123"
        assert "Đã lưu cấu hình" in page.locator("#toast-text").inner_text()
        assert not dialogs

        # Theme toggle switches between light and dark
        before_theme = page.evaluate("document.documentElement.dataset.theme")
        page.locator("#theme-toggle").click()
        after_theme = page.evaluate("document.documentElement.dataset.theme")
        assert before_theme != after_theme
    finally:
        srv.shutdown()
