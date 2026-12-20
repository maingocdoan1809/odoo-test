"""Switch profile (`o.as_profile`) or change the current user's language (`o.control.set_lang` / `as_lang`).

Two ways to check multiple languages (e.g. English + Japanese) in one testcase with shared evidence:
- `with o.as_profile("admin_ja"):` opens an isolated browser context for another workspace profile (safe with parallel workers).
- `o.control.set_lang("ja_JP")` / `with o.control.as_lang("ja_JP"):` updates the current user's `lang` on `res.users`
  (allowed for any signed-in user via SELF_WRITEABLE_FIELDS), reloads the page, and restores the original language on exit/close.
"""
from contextlib import contextmanager

from .. import workspace
from ..odoo.rpc import Odoo as Rpc
from . import js
from .errors import ToolError


def active_langs(rpc):
    """Active languages installed in this Odoo database: [{'code': 'en_US', 'name': 'English (US)'}, ...]."""
    return rpc.search_read("res.lang", [["active", "=", True]], ["code", "name"], limit=100, order="code")


def current_lang(o):
    """Language code of the active signed-in session (e.g. 'en_US', 'ja_JP')."""
    return (o.rpc.user_context or {}).get("lang") or "en_US"


def _reset_data_lang(o):
    data = getattr(o, "data", None)
    if data is not None:
        data._lang = None


def set_lang(o, code, *, reload_page=True):
    """Switch the current signed-in user's Odoo language to `code` (e.g. 'ja_JP', 'en_US') and reload the screen.
    Returns the previous language code. The original language is remembered so `restore_lang(o)` puts it back on close."""
    code = str(code or "").strip()
    if not code:
        raise ToolError("set_lang(code) needs a language code such as 'en_US' or 'ja_JP'.")
    prev = current_lang(o)
    if prev == code:
        return prev
    installed = active_langs(o.rpc)
    if not any(row.get("code") == code for row in installed):
        choices = ", ".join(f"{r['code']} ({r.get('name', '')})" for r in installed) or "(none)"
        raise ToolError(f"Language {code!r} is not active in this Odoo database. Active languages: {choices}.")
    if getattr(o, "_orig_lang", None) is None:
        o._orig_lang = prev
    o.rpc.call("res.users", "write", [[o.rpc.uid], {"lang": code}], write=True)
    o.rpc.user_context = {**(o.rpc.user_context or {}), "lang": code}
    _reset_data_lang(o)
    if reload_page:
        o.page.reload(wait_until="domcontentloaded", timeout=30000)
        o._wait_view()
        o.settle()
    return prev


def restore_lang(o):
    """Restore the user's original language if `set_lang` changed it during this run."""
    orig = getattr(o, "_orig_lang", None)
    if orig is None:
        return None
    o._orig_lang = None
    if current_lang(o) != orig:
        o.rpc.call("res.users", "write", [[o.rpc.uid], {"lang": orig}], write=True)
        o.rpc.user_context = {**(o.rpc.user_context or {}), "lang": orig}
        _reset_data_lang(o)
    return orig


@contextmanager
def as_lang(o, code):
    """Temporarily switch the current user's language inside a `with` block and restore it on exit."""
    prev = set_lang(o, code)
    try:
        yield code
    finally:
        if current_lang(o) != prev:
            set_lang(o, prev)


@contextmanager
def as_profile(o, profile):
    """Run checks as another configured workspace profile (e.g. a Japanese-locale user) in an isolated browser context.
    Evidence and step checks inside the block stay in the current case's steps and evidence sheet."""
    ws_name = getattr(o, "ws", None)
    env_name = getattr(o, "env_name", "main")
    if not ws_name:
        raise ToolError("o.as_profile() requires a workspace-backed session (o.ws is not set).")
    ws_data = workspace.load(ws_name)
    env = workspace.env(ws_data, env_name)
    login, password = workspace.credentials(ws_data, env_name, profile)
    ctx = o.page.context.browser.new_context(viewport=o.page.viewport_size, device_scale_factor=1, ignore_https_errors=True)
    rpc = Rpc(env["url"], env["db"], browser_request=ctx.request)
    try:
        rpc.login(login, password)
        page = ctx.new_page()
        page.set_default_timeout(10000)
        page.add_init_script(js.PENDING_HOOK)
        page.goto(env["url"] + "/web", wait_until="domcontentloaded", timeout=45000)
    except Exception:
        ctx.close()
        raise
    saved = (o.page, o.rpc, getattr(o, "profile", None), o.model, o.action_xmlid, o.screens, getattr(o, "_orig_lang", None))
    o.page, o.rpc, o.profile, o.model, o.action_xmlid, o.screens, o._orig_lang = page, rpc, profile, None, None, {}, None
    _reset_data_lang(o)
    o.settle()
    try:
        yield o
    except BaseException as exc:
        # The failure picture must show the page where it failed, not the first page the finally block puts back.
        try:
            o.shot(f"ERROR as {profile}: {str(exc)[:80]}", ok=False)
        except Exception:
            pass
        raise
    finally:
        try:
            restore_lang(o)
        finally:
            o.page, o.rpc, o.profile, o.model, o.action_xmlid, o.screens, o._orig_lang = saved
            _reset_data_lang(o)
            try:
                page.close()
            finally:
                ctx.close()
