"""o.free(...): the escape hatch for what no dedicated o.* method can do (public URL, raw HTTP, RPC as the attack under test,
any page operation). The AI names the action and passes the parameters; everything is logged under log["free"] and shown in the
report. A step that uses it still needs an o.expect_* that proves the result on screen."""
import json
from urllib.parse import urljoin

from .errors import ToolError

FORBIDDEN_PATHS = ("/web/database",)       # never create, drop, duplicate or restore a database (CLAUDE.md environment rules)
PAGE_OPS = {"click", "dblclick", "fill", "type", "press", "check", "uncheck", "select", "hover", "wait", "text", "eval"}


class Free:
    """Actions: ui (by meaning, no CSS), http, rpc, page, shot. Opening a page is o.open(url, public=...), not o.free. See each method for its parameters."""

    def __init__(self, o):
        from .gap import Ui
        self.o, self.home, self._public, self._ui = o, None, None, Ui(o)

    def __call__(self, action, why, **params):
        if not isinstance(why, str) or len(why.strip()) < 8:
            raise ToolError("o.free(action, why, ...): `why` must say, in a sentence, why no dedicated o.* method fits.")
        fn = getattr(self, "do_" + str(action), None)
        if fn is None:
            names = sorted(n[3:] for n in dir(self) if n.startswith("do_"))
            raise ToolError(f"o.free has no action {action!r}. Actions: {', '.join(names)}.")
        entry = {"action": action, "why": why, "params": _short(params), "step": (self.o.current or {}).get("n")}
        self.o.log.setdefault("free", []).append(entry)
        try:
            out = fn(**params)
        except TypeError as e:
            raise ToolError(f"o.free({action!r}) got wrong parameters: {e}") from e
        entry["result"] = _short(out)
        return out

    # url -----------------------------------------------------------------------------------------------------------------
    def _url(self, path):
        path = str(path)
        low = path.lower()
        if any(low.startswith(p) or "/" + p.strip("/") in low for p in FORBIDDEN_PATHS):
            raise ToolError(f"o.free refuses {path!r}: databases are never created, dropped or restored by a test.")
        return urljoin(self.o.rpc.url + "/", path.lstrip("/")) if "://" not in path else path

    def do_goto(self, path, public=False, wait="load"):
        """Open a URL on the Odoo server. public=True uses a fresh browser context with no login, as an anonymous visitor.
        Later o.expect_* and screenshots read this page until close_public."""
        o = self.o
        if public:
            if self._public is None:
                self.home = o.page
                ctx = o.page.context.browser.new_context(viewport=o.page.viewport_size, ignore_https_errors=True)
                self._public = ctx.new_page()
            o.page = self._public
        o.page.goto(self._url(path), wait_until=wait, timeout=30000)
        o.settle()
        o.model = None
        return o.page.url

    def do_close_public(self):
        """Return to the signed-in page after a public visit."""
        if self._public is not None:
            ctx = self._public.context
            self._public.close()
            ctx.close()
            self.o.page, self.home, self._public = self.home, None, None
            self.o.model = None
        return self.o.page.url

    # http / rpc ----------------------------------------------------------------------------------------------------------
    def do_http(self, path, method="GET", json_body=None, form=None, headers=None, public=False):
        """Raw HTTP request with the browser's cookies (public=True: none). Returns {status, text(first 4000 chars)}."""
        if json_body is not None and form is not None:
            raise ToolError("o.free('http') takes json_body or form, not both.")
        url = self._url(path)
        kw = {"method": method, "headers": headers or {}}
        if json_body is not None:
            kw["data"] = json_body
        elif form is not None:
            kw["form"] = form
        if public:
            ctx = self.o.page.context.browser.new_context(ignore_https_errors=True)
            try:
                resp = ctx.request.fetch(url, **kw)
                return {"status": resp.status, "text": resp.text()[:4000]}
            finally:
                ctx.close()
        resp = self.o.page.context.request.fetch(url, **kw)
        return {"status": resp.status, "text": resp.text()[:4000]}

    def do_rpc(self, model, method, args=None, kwargs=None):
        """Any model method over RPC as the logged-in user, writes included. Use it for the attack or input the testcase sends;
        the result must still be proved on screen. Logged as an rpc write."""
        out = self.o.rpc.call(model, method, args or [], kwargs or {}, write=True)
        self.o.log["rpc_writes"].append({"op": method, "model": model, "free": True})
        return out

    # page ----------------------------------------------------------------------------------------------------------------
    def do_page(self, op, selector=None, value=None, timeout=10):
        """One Playwright operation on the page on display: click, dblclick, fill, type, press, check, uncheck, select, hover,
        wait, text (inner text), eval (JavaScript expression in `value`)."""
        if op not in PAGE_OPS:
            raise ToolError(f"o.free page op {op!r} unknown. Ops: {', '.join(sorted(PAGE_OPS))}.")
        page, ms = self.o.page, timeout * 1000
        if op == "eval":
            return page.evaluate(value)
        loc = page.locator(selector)
        if op == "wait":
            loc.first.wait_for(state=value or "visible", timeout=ms)
        elif op == "text":
            return loc.first.inner_text(timeout=ms)
        elif op in ("click", "dblclick", "hover", "check", "uncheck"):
            getattr(loc.first, op)(timeout=ms)
        elif op == "fill":
            loc.first.fill(str(value), timeout=ms)
        elif op == "type":
            loc.first.press_sequentially(str(value), timeout=ms)
        elif op == "press":
            loc.first.press(str(value), timeout=ms)
        elif op == "select":
            loc.first.select_option(value, timeout=ms)
        self.o.settle()
        return None

    def do_ui(self, op, name=None, field=None, within=None, value=None, nth=None, exact=False, timeout=10):
        """Act on what is visible by meaning, no CSS: op click|dblclick|hover|fill|type|press|select|check|uncheck|text|wait|count,
        name= visible text/label/placeholder, field= technical field name, within= dialog title or tab text, nth= when several
        match. Picks the one editable match when a field is shown twice. Takes before/after shots."""
        return self._ui(op, name=name, field=field, within=within, value=value, nth=nth, exact=exact, timeout=timeout)

    def do_shot(self, caption):
        """Screenshot of the page on display, as evidence of the current step."""
        item = self.o.shot(caption)
        return item["path"] if item else None


def _short(value, limit=300):
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except Exception:
        text = str(value)
    return text if len(text) <= limit else text[:limit] + "..."
