import http.server
import threading

import pytest

from oqa.ui.errors import ToolError
from oqa.ui.script import Script

PAGE = b"""<button onclick="const d=document.createElement('div');d.className='o_blockUI';d.textContent='loading';document.body.append(d);
fetch('/web/dataset/call_kw/x.model/load_data').then(()=>d.remove())">Go</button>"""


class Server(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *args):
        pass


class Odoo:
    def __init__(self, page):
        self.page = page

    def settle(self):
        self.page.locator(".o_blockUI").wait_for(state="detached", timeout=5000)


def test_hold_keeps_the_loading_screen_until_release():
    playwright = pytest.importorskip("playwright.sync_api")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            script = Script(Odoo(page))
            script.hold("load_data")
            with pytest.raises(ToolError):
                script.release()                                 # nothing was called yet
            page.get_by_role("button", name="Go").click()
            page.wait_for_timeout(500)
            assert script.holding and page.locator(".o_blockUI").count() == 1
            script.release()
            assert not script.holding and page.locator(".o_blockUI").count() == 0
            browser.close()
    finally:
        server.shutdown()
