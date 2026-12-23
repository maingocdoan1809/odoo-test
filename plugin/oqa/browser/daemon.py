"""The background process that holds one signed-in browser. Loopback only, token on every request, one request at a time.

`python -m oqa.browser.daemon --name N --ws W --env E --profile P --out DIR [--headed]`
It writes `<out>/daemon.json` (pid, port, token) when ready and `<out>/commands.jsonl` for every command it runs.
"""
import argparse
import hmac
import json
import os
import secrets
import time
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .. import home
from ..home import Journal
from .live import open_live

IDLE_SECONDS = 2 * 60 * 60


class Server(HTTPServer):
    request_queue_size = 64                                          # callers wait here while an operation runs


def window_closed(live) -> bool:
    """The user closed the window, or Chromium crashed: this process has nothing left to drive."""
    browser = getattr(live, "browser", None)
    if browser is None:
        return False
    with suppress(Exception):
        live.page.wait_for_timeout(1)                                # lets Playwright hear about it
    return not browser.is_connected() or live.page.is_closed()


def serve(live, out: Path, name):
    token = secrets.token_urlsafe(24)
    commands = Journal(out / "commands.jsonl")
    state = {"last": time.time(), "stop": False}

    def call(method, params):
        if method == "ping":
            return {"pid": os.getpid()}
        if method == "close":
            state["stop"] = True
            return {"closed": name}
        if method == "reset":                                       # a new case starts on the first account and tab
            state["stop"] = window_closed(live)
            if state["stop"]:
                raise RuntimeError("the browser window was closed")
            script = getattr(getattr(live, "o", None), "script", None)
            if script:
                script.restore()
            getattr(getattr(live, "o", None), "home_identity", lambda: None)()
            return {"reset": name}
        if method == "button_context":
            from ..ui.controls import button_context
            return button_context(live.o, params["op"], params["before"], params["after"])
        if method == "capture":
            target = out / "evidence" / f"{params['name']}.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            page = getattr(live, "o", live).page                                  # the tab and account now shown
            if params.get("full"):
                from ..ui.full_page import picture
                target.write_bytes(picture(page))
            else:
                page.screenshot(path=str(target))
            return {"path": str(target)}
        if method == "do":
            meta, request = params.get("meta") or {}, {"command": params["command"], "args": params.get("args") or {}}
            commands.add("command", **meta, op=params.get("op") or params["command"], input=request["args"])
            started = time.monotonic()
            reply = live.dispatcher.execute(request)
            state["stop"] = not reply["ok"] and window_closed(live)
            commands.add("output", **meta, ms=round((time.monotonic() - started) * 1000), ok=reply["ok"], code=reply["code"], message=reply["message"], data=reply["data"],
                         expected=reply["expected"], actual=reply["actual"], evidence=reply["evidence"], picture=reply.get("picture"))
            return reply
        raise ValueError(f"unknown method {method!r}")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/call" or not hmac.compare_digest(self.headers.get("X-OQA-Token", "").encode(), token.encode()):
                self.send_error(403)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                reply = {"ok": True, "result": call(body["method"], body.get("params") or {})}
            except Exception as error:   # the daemon must survive a bad request or a failed operation
                reply = {"ok": False, "error": f"{type(error).__name__}: {str(error).splitlines()[0] if str(error) else ''}"}
            data = json.dumps(reply, ensure_ascii=False, default=str).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            state["last"] = time.time()

    server = Server(("127.0.0.1", 0), Handler)
    server.timeout = 1
    home.write_json(out / "daemon.json", {"pid": os.getpid(), "port": server.server_port, "token": token, "name": name,
                                          "ws": live.ws, "env": live.env, "profile": live.profile, "out": str(out)}, private=True)
    try:
        while not state["stop"] and time.time() - state["last"] < IDLE_SECONDS:
            server.handle_request()
    finally:
        server.server_close()
        if (home.read_json(out / "daemon.json") or {}).get("token") == token:          # another browser may have taken the name
            (out / "daemon.json").unlink(missing_ok=True)


def main(argv=None):
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--ws", required=True)
    parser.add_argument("--env", default="main")
    parser.add_argument("--profile", default="admin")
    parser.add_argument("--out", required=True)
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        try:
            live = open_live(playwright, args.ws, args.env, args.profile, args.headed, out)
        except Exception as error:
            home.write_json(out / "daemon-error.json", {"error": str(error)})
            raise
        try:
            serve(live, out, args.name)
        finally:
            live.context.close()
            live.browser.close()


if __name__ == "__main__":
    main()
