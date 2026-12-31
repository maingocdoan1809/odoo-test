"""Screens a project draws itself have no fixed structure, so they get no fixed operations: a command carries Playwright code that
runs on the page already open. Odoo's own views keep their operations."""
import ast
import re

from .errors import ExpectFailed, ToolError


def parse(code):
    """(statements, last expression or None) of a block of Python. ValueError when it is not Python."""
    if not isinstance(code, str) or not code.strip():
        raise ValueError("playwright: code is Python that uses `page`")
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        raise ValueError(f"playwright: line {error.lineno}: {error.msg}") from error
    last = tree.body.pop() if isinstance(tree.body[-1], ast.Expr) else None
    return tree, last and ast.Expression(last.value)


class Script:
    def __init__(self, o):
        self.o = o
        self._cdp, self._viewport = None, None
        self._cdp_page = None
        self._hold = None                                        # (pattern, requests waiting) while a server call is held

    @property
    def holding(self):
        """A server call is held: the loading screen stays up, so nothing waits for Odoo to be quiet."""
        return self._hold is not None

    def hold(self, method):
        """Keep the answer to the next calls of `method` back until `release`, so what the screen shows meanwhile can be checked and photographed."""
        if self._hold:
            raise ToolError("hold: a call is already held, release it first.")
        pattern, waiting = re.compile(rf"/web/dataset/call_(kw|button)/[^?#]*\b{re.escape(method)}\b"), []
        self.o.page.route(pattern, waiting.append)
        self._hold = pattern, waiting

    def release(self):
        """Send the held calls to the server and wait for the screen to finish."""
        if not self._hold:
            raise ToolError("release: nothing is held.")
        if not self._hold[1]:
            raise ToolError("release: the screen never called the method named by `hold`, so nothing was checked while it was loading.")
        self._let_go()
        self.o.settle()

    def _let_go(self):
        (pattern, waiting), self._hold = self._hold, None
        for route in waiting:
            route.continue_()
        self.o.page.unroute(pattern)

    def _session(self, page):
        """The DevTools session of `page`. One that belongs to a page that is gone, or that Chromium ended, is replaced."""
        from playwright.sync_api import Error

        if self._cdp and self._cdp_page is page:
            try:
                self._cdp.send("Page.getNavigationHistory")
                return self._cdp
            except Error:
                pass
        self._cdp, self._cdp_page = page.context.new_cdp_session(page), page
        return self._cdp

    def _run(self, code, why):
        """Run `code` with `page`, `expect` (Playwright's) and `cdp` (DevTools session of the page); the value of the last expression."""
        from playwright.sync_api import Error, expect

        if len(str(why).strip()) < 8:
            raise ToolError("playwright: `why` says what the code does, in a sentence.")
        page = self.o.page
        self._viewport = self._viewport or page.viewport_size
        body, last = parse(code)
        names = {"page": page, "expect": expect, "cdp": self._session(page)}
        self.o.log.setdefault("free", []).append({"action": "playwright", "why": why, "params": {"code": code},
                                                  "step": (self.o.current or {}).get("n")})
        try:
            exec(compile(body, "<recipe>", "exec"), names)
            return eval(compile(last, "<recipe>", "eval"), names) if last else None
        except (AssertionError, ExpectFailed, Error):
            raise
        except Exception as error:
            raise ToolError(f"playwright code failed: {type(error).__name__}: {error}", self.o.diagnose()) from error

    def playwright(self, code, why):
        value = self._run(code, why)
        self.o.settle()
        return value if isinstance(value, (str, int, float, bool, list, dict, type(None))) else str(value)

    def expect_playwright(self, code, why, highlight=None):
        """A check: it fails on a failed `assert` or `expect(...)`, or when the last expression is False. It only reads."""
        try:
            value = self._run(code, why)
        except AssertionError as error:
            raise ExpectFailed(f"{why}: {str(error)[:300] or 'assertion failed'}", why, str(error)[:300] or "assertion failed") from error
        if value is False:
            raise ExpectFailed(f"{why}: the check is False", why, False)
        targets = [self.o.page.locator(highlight).first] if highlight else []
        self.o._check("playwright", why, targets, expected=why)
        return value if isinstance(value, (str, int, float, list, dict)) else why

    def restore(self):
        """Before the next case: the window and timezone of a normal machine."""
        from playwright.sync_api import Error

        if self._hold:                                                   # the case stopped before `release`
            try:
                self._let_go()
            except Error:
                pass
        if self._cdp:
            try:
                self._cdp.send("Emulation.setTimezoneOverride", {"timezoneId": ""})
            except Error:                                                # the session ended, and what it had set ended with it
                self._cdp = None
        if self._viewport and self.o.page.viewport_size != self._viewport:
            self.o.page.set_viewport_size(self._viewport)
