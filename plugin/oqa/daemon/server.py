"""Authenticated loopback RPC with a single, fair browser owner."""
from collections import deque
from concurrent.futures import Future, TimeoutError as FutureTimeout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import math
import os
import re
import secrets
from threading import Condition, Thread
from time import monotonic, time

from ..runtime.client import error
from .browser import Browsers
from ..runtime.platform import directory, mutex, own_children, secure_directory


class Owner:
    def __init__(self, browsers, ttl=900, *, clock=monotonic):
        self.browsers, self.ttl = browsers, ttl
        self.condition = Condition()
        self.queues = {}
        self.clock = clock
        self.idle_since = self.clock()
        self.closing = False

    def submit(self, request):
        timeout = request["timeout_s"]
        future = Future()
        with self.condition:
            if self.closing or sum(map(len, self.queues.values())) >= 256:
                return error("BUSY", "Daemon busy or stopping")
            self.queues.setdefault(request["session"], deque()).append((request, future, self.clock() + timeout))
            self.condition.notify()
        try:
            return future.result(timeout)
        except FutureTimeout:
            started = not future.cancel()
            code = "WRITE_OUTCOME_UNKNOWN" if started and request["write"] else "TIMEOUT"
            return error(code, "Command timed out; inspect the current state before continuing")

    def run(self):
        try:
            while True:
                with self.condition:
                    while not self.queues:
                        left = self.ttl - (self.clock() - self.idle_since)
                        if left <= 0:
                            self.closing = True
                            return
                        self.condition.wait(left)
                    key = next(iter(self.queues))
                    queue = self.queues.pop(key)
                    req, future, deadline = queue.popleft()
                    if queue:
                        self.queues[key] = queue
                if not future.set_running_or_notify_cancel():
                    continue
                try:
                    reply = (self.browsers.handle(req) if self.clock() < deadline
                             else error("TIMEOUT", "Expired in queue"))
                    if req["write"] and reply.get("code") in ("TIMEOUT", "DAEMON_DISCONNECTED"):
                        reply = error("WRITE_OUTCOME_UNKNOWN", "Verify state before retrying")
                except Exception as exc:
                    code = "WRITE_OUTCOME_UNKNOWN" if req["write"] else "TOOL_GAP"
                    reply = error(code, str(exc).split("Call log:")[0][:400])
                future.set_result(reply)
                self.idle_since = self.clock()
        finally:
            self.browsers.stop()


def validate(raw):
    if not isinstance(raw, dict):
        raise ValueError()
    req = {"session": "default", "args": {}, "write": False, "timeout_s": 30, **raw}
    if (not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}", req["session"])
            or not isinstance(req.get("command"), str) or not isinstance(req["args"], dict)
            or type(req["write"]) is not bool or type(req["timeout_s"]) not in (int, float)
            or not math.isfinite(req["timeout_s"]) or not 0 < req["timeout_s"] <= 600):
        raise ValueError()
    from ..command_spec import write_command
    req["write"] = req["write"] or write_command(req["command"], req["args"])
    return req


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.connection.settimeout(5)
        if (self.path != "/exec" or self.headers.get("Origin") is not None
                or not hmac.compare_digest(self.headers.get("X-OQA-Token", "").encode(), self.server.token.encode())):
            self.send_error(403)
            return
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 1048576:
                raise ValueError()
            req = validate(json.loads(self.rfile.read(length)))
        except (ValueError, TypeError, OverflowError, RecursionError):
            result = error("USAGE", "Invalid request")
        else:
            result = ({"pid": os.getpid()} if req["command"] == "ping"
                      else self.server.owner.submit(req))
        body = json.dumps(result, ensure_ascii=False, default=str).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve():
    with mutex("owner", 0):
        own_children()
        secure_directory()
        path = directory() / "server.json"
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.token = secrets.token_urlsafe(32)
            server.owner = Owner(Browsers(), float(os.getenv("OQA_DAEMON_TTL", "900")))
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(pid=os.getpid(), port=server.server_port,
                                           token=server.token, started_at=time())), encoding="utf8")
            os.replace(tmp, path)
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                server.owner.run()
            finally:
                path.unlink(missing_ok=True)
                server.shutdown()
