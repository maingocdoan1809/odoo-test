"""A loopback web server with a one-time token in the URL. It never listens beyond 127.0.0.1."""
import secrets
import platform
import subprocess
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def open_url(url):
    """Open `url` in the user's browser. Under WSL that is the Windows browser, which Python's webbrowser cannot reach."""
    if "microsoft" in platform.release().lower():
        try:
            subprocess.run(["powershell.exe", "-NoProfile", "-Command", "Start-Process", f"'{url}'"], capture_output=True, timeout=15)
            return
        except (OSError, subprocess.TimeoutExpired):
            pass
    webbrowser.open(url)


class Page:
    """One page: `get(path, query) -> (status, body[, content_type])`."""

    def get(self, path, query):
        raise NotImplementedError


def serve(make_page, open_browser=True, announce=print):
    """Run the page built by `make_page(token)` until Ctrl+C. Returns the page."""
    token = secrets.token_urlsafe(16)
    page = make_page(token)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, html, content_type="text/html; charset=utf-8"):
            body = html if isinstance(html, bytes) else html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self, query):
            return query.get("token", [""])[0] == token and self.client_address[0] == "127.0.0.1"

        def do_GET(self):
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if not self._allowed(query):
                return self._send(403, "Forbidden")
            self._send(*page.get(url.path, query))

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    url = f"http://127.0.0.1:{server.server_port}/?token={token}"
    page.url = url
    announce(url)
    if open_browser:
        open_url(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return page
