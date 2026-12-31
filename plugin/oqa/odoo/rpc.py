"""JSON-RPC to Odoo with a session cookie, as one user (a profile). Used for metadata, setup data and lookups, never to judge a verdict."""
import copy
import datetime as dt
import http.client
import http.cookiejar
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import OqaError
from . import RpcError as RpcError

READ_METHODS = {"search_read", "search_count", "read", "read_group", "fields_get", "name_search", "get_views", "check_access_rights",
                "search", "default_get", "onchange", "web_read"}


def _json_value(value):
    if isinstance(value, dt.datetime):
        if value.utcoffset() is not None:
            value = value.astimezone(dt.timezone.utc).replace(tzinfo=None)
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, dt.date):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def resolve_action_buttons(odoo, buttons):
    """Give `type="action"` buttons the XML ID of their action: the arch only carries the database-specific id."""
    numeric = [b for b in buttons if b["type"] == "action" and b["name"].isdigit()]
    ids = sorted({int(b["name"]) for b in numeric})
    if not ids:
        return
    try:
        rows = odoo.call("ir.model.data", "search_read",
                         [[["model", "=like", "ir.actions.%"], ["res_id", "in", ids]]],
                         {"fields": ["module", "name", "res_id"], "order": "module, name"})
    except RpcError:
        return
    known = {}
    for r in rows:
        known.setdefault(r["res_id"], f"{r['module']}.{r['name']}")
    for b in numeric:
        if int(b["name"]) in known:
            b["action"] = known[int(b["name"])]


class Odoo:
    def __init__(self, url, db="", *, browser_request=None):
        from .rpc_transport import PersistentHTTP, PersistentHTTPS

        self.url, self.db = url.rstrip("/"), db
        self.jar = http.cookiejar.CookieJar()
        self._lock = threading.RLock()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar),
                                                  PersistentHTTP(self._lock), PersistentHTTPS(self._lock))
        self.browser_request = browser_request
        self.uid = None
        self.version = None
        self.user_context = {}
        self._fields = {}

    def _post(self, route, params, timeout=60, *, retry=False):
        body = json.dumps({"jsonrpc": "2.0", "method": "call", "params": params}, default=_json_value).encode()
        headers = {"Content-Type": "application/json"}
        delays = (0.3, 0.8) if retry else ()
        for attempt in range(len(delays) + 1):
            try:
                if self.browser_request is not None:
                    resp = self.browser_request.post(self.url + route, data=body, headers=headers, timeout=timeout * 1000)
                    try:
                        answer = resp.json()
                    finally:
                        resp.dispose()
                else:
                    req = urllib.request.Request(self.url + route, data=body, headers=headers)
                    req.oqa_read_only = retry
                    with self._lock:
                        with self.opener.open(req, timeout=timeout) as resp:
                            answer = json.loads(resp.read().decode("utf-8"))
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, OSError) as e:
                if attempt < len(delays):
                    time.sleep(delays[attempt])
                    continue
                reason = e.reason if hasattr(e, "reason") else e
                raise RpcError(f"Odoo at {self.url} does not answer ({reason}). Is it running?") from e
            except (json.JSONDecodeError, ValueError) as e:
                raise RpcError(f"Odoo at {self.url}{route} returned non-JSON response ({e}).") from e
            except Exception as e:
                if isinstance(e, OqaError):
                    raise
                raise RpcError(f"Odoo request {route} failed ({e}).") from e
            if not isinstance(answer, dict):
                raise RpcError(f"Odoo at {self.url}{route} returned unexpected payload.")
            if answer.get("error"):
                err = answer["error"]
                msg = (err.get("data") or {}).get("message") or err.get("message") or ""
                transient = any(tok in msg.lower() for tok in ("could not serialize access", "deadlock detected"))
                if transient and attempt < len(delays):
                    time.sleep(delays[attempt])
                    continue
                raise RpcError(f"Odoo refused {route}: {msg}")
            return answer.get("result")

    def server_version(self):
        info = self._post("/web/webclient/version_info", {}, retry=True)
        self.version = info.get("server_version_info") or [0]
        return info.get("server_version", "")

    @property
    def major(self):
        if self.version is None:
            self.server_version()
        v = self.version[0]
        return int(str(v).replace("saas~", "").split(".")[0]) if v else 0

    def _bind_db(self):
        """Put the database in the session cookie first, like a browser does. Without it Odoo authenticates with
        `request.env` unset, and modules that read it during login (OCA auditlog) crash."""
        url = f"{self.url}/web/login?{urllib.parse.urlencode({'db': self.db})}"
        try:
            if self.browser_request is not None:
                self.browser_request.get(url, timeout=60000).dispose()
            else:
                with self._lock, self.opener.open(url, timeout=60) as resp:
                    resp.read()
        except Exception:
            pass  # the login below reports what is wrong with the server

    def login(self, login, password):
        if not self.db:
            dbs = self._post("/web/database/list", {}) or []
            if len(dbs) != 1:
                raise RpcError(f"Odoo at {self.url} has {len(dbs)} databases ({', '.join(dbs[:8])}): set db in the workspace environment.")
            self.db = dbs[0]
        self._bind_db()
        info = self._post("/web/session/authenticate", {"db": self.db, "login": login, "password": password})
        if not info or not info.get("uid"):
            raise RpcError(f"Login {login} refused by {self.url} (db {self.db}): wrong password, or two-factor is on for this account.")
        self.uid = info["uid"]
        self.user_context = info.get("user_context") or {}
        self.version = info.get("server_version_info") or None
        if self.version is None:
            self.server_version()
        return self

    def in_lang(self, code):
        """The same signed-in session, answering in another language. Nothing changes for the user."""
        other = copy.copy(self)
        other.user_context, other._fields = {**self.user_context, "lang": code}, {}
        return other

    def call(self, model, method, args=None, kwargs=None, write=False, timeout=60):
        if method not in READ_METHODS and (model, method) != ("ir.ui.menu", "load_menus") and not write:
            raise RpcError(f"{model}.{method} changes data: only setup code may call it (data.create / data.write / data.call).")
        kwargs = dict(kwargs or {})
        kwargs.setdefault("context", self.user_context)
        return self._post(f"/web/dataset/call_kw/{model}/{method}", {"model": model, "method": method, "args": args or [], "kwargs": kwargs},
                          timeout, retry=not write and method in READ_METHODS)

    def search_read(self, model, domain=None, fields=None, limit=80, order=None):
        kw = {"fields": fields or ["display_name"], "limit": limit}
        if order:
            kw["order"] = order
        return self.call(model, "search_read", [domain or []], kw)

    def fields(self, model):
        with self._lock:
            cached = self._fields.get(model)
        if cached is None:
            cached = self.call(model, "fields_get", [], {"attributes": ["string", "type", "relation", "relation_field", "domain", "required", "readonly", "selection", "depends"]})
            with self._lock:
                self._fields[model] = cached
        return cached

    def xmlid(self, xmlid):
        """(model, id) of an XML ID, read with the user's rights."""
        module, _, name = xmlid.partition(".")
        rows = self.search_read("ir.model.data", [["module", "=", module], ["name", "=", name]], ["model", "res_id"], limit=1)
        if not rows:
            raise RpcError(f"XML ID {xmlid} does not exist on {self.url} (db {self.db}).")
        return rows[0]["model"], rows[0]["res_id"]

    def action(self, xmlid):
        model, rid = self.xmlid(xmlid)
        if model == "ir.actions.client":
            raise RpcError(f"{xmlid} is a screen the project draws itself (client action). Go there with `playwright` through its menu, and look at it with `oqa browser map`.")
        rows = self.call(model, "read", [[rid]], {"fields": ["res_model", "name", "domain", "context", "view_mode", "type", "views", "view_id", "search_view_id"]})
        if not rows:
            raise RpcError(f"Action {xmlid} is not readable by this user.")
        return {**rows[0], "id": rid}

    def get_views(self, model, views):
        """views: [(view_id_or_False, type)]. Works on 16+ (get_views)."""
        return self.call(model, "get_views", [], {"views": [[v or False, t] for v, t in views], "options": {}})
