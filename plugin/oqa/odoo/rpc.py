"""JSON-RPC to Odoo with a session cookie, as one user. Metadata and lookups only: never a verdict."""
import http.cookiejar
import json
import urllib.error
import urllib.request

from . import RpcError


class Odoo:
    def __init__(self, url, db, timeout=30):
        self.url, self.db, self.timeout = url.rstrip("/"), db, timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.uid = None
        self.version = None

    def post(self, route, params):
        body = json.dumps({"jsonrpc": "2.0", "method": "call", "params": params}).encode()
        request = urllib.request.Request(self.url + route, body, {"Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                answer = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            raise RpcError(f"Cannot reach {self.url}: {error}") from error
        if answer.get("error"):
            data = answer["error"].get("data") or {}
            raise RpcError(data.get("message") or answer["error"].get("message") or "Odoo error")
        return answer.get("result")

    def login(self, login, password):
        result = self.post("/web/session/authenticate", {"db": self.db, "login": login, "password": password})
        if not result or not result.get("uid"):
            raise RpcError(f"Login {login!r} was refused on database {self.db!r}: wrong login, password or database.")
        self.uid = result["uid"]
        self.version = (result.get("server_version_info") or [None])[0] or result.get("server_version")
        return self

    def call(self, model, method, args=None, kwargs=None):
        return self.post("/web/dataset/call_kw", {"model": model, "method": method, "args": args or [], "kwargs": kwargs or {}})
