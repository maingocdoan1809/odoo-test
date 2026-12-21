"""Developer mode and company/menu checks through the Odoo web client."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..odoo.meta import action_view_modes
from .errors import Blocked, ToolError, norm

DEBUG = ".o_debug_manager"
COMPANY = ".o_switch_company_menu button"
COMPANY_ITEMS = ".o_switch_company_menu_items .o_switch_company_item"
MENU_ITEMS = ".o_menu_sections .dropdown-toggle, .o_menu_sections a, .o_menu_sections .dropdown-item, .o_menu_sections button"
CRUMBS = ".o_breadcrumb a"


def active_record_id(url):
    parsed = urlsplit(url)
    match = re.search(r"/(\d+)/?$", parsed.path) or re.search(r"(?:^|&)id=(\d+)(?:&|$)", parsed.fragment)
    return int(match.group(1)) if match else None


def _load_action(o, url, xmlid):
    """A failed Odoo view RPC can leave only Discuss on screen. A locator repair cannot fix that."""
    from playwright.sync_api import Error as BrowserError

    target = urlsplit(url)
    responses = []

    def collect(response):
        parsed = urlsplit(response.url)
        if (parsed.netloc == target.netloc and o.model
                and parsed.path.startswith(f"/web/dataset/call_kw/{o.model}/")):
            responses.append(response)

    o.page.on("response", collect)
    try:
        o.page.goto(url, wait_until="domcontentloaded", timeout=30000)
        o._wait_view()
    except ToolError as failure:
        for response in reversed(responses):
            try:
                body = response.json()
            except (BrowserError, ValueError):
                continue
            error = body.get("error") if isinstance(body, dict) else None
            if not isinstance(error, dict):
                continue
            data = error.get("data")
            message = (data.get("message") if isinstance(data, dict) else None) or error.get("message")
            if message:
                raise Blocked(f"Odoo could not open {xmlid}: {norm(message)[:300]}") from failure
        raise
    finally:
        o.page.remove_listener("response", collect)


def open_window_action(o, xmlid, action, record):
    """Open an XML-ID action and recover once from Odoo's Discuss fallback."""
    target = urlsplit(o.rpc.url + o._action_url(action["id"], record))
    debug = [pair for pair in parse_qsl(urlsplit(o.page.url).query, keep_blank_values=True) if pair[0] == "debug"]
    if debug:
        target = target._replace(query=urlencode([*parse_qsl(target.query), *debug]))
    url = urlunsplit(target)
    modes = action_view_modes(action)
    initial_view = "form" if record else (modes[0] if modes else None)
    for _ in range(2):
        o.model, o.action_xmlid = action.get("res_model"), xmlid
        o.action_view_modes, o.default_view = modes, initial_view
        _load_action(o, url, xmlid)
        path = urlsplit(o.page.url).path.rstrip("/")
        if action.get("type") != "ir.actions.act_window" or path not in {"/odoo/discuss", "/web/discuss"}:
            return
    raise ToolError(f"Odoo redirected {xmlid!r} to Discuss after retrying.", o.diagnose())


class Navigation:
    def breadcrumbs(self):
        """Read the available breadcrumb links in navigation order."""
        return [norm(crumb.inner_text()) for crumb in self.o.visible(CRUMBS, self.o.page, timeout=0)]

    def back(self, label=None):
        """Open the previous breadcrumb or one uniquely named breadcrumb."""
        o = self.o
        crumbs = o.visible(CRUMBS, o.page, timeout=1)
        if label is not None:
            crumbs = [crumb for crumb in crumbs if norm(crumb.inner_text()) == norm(label)]
            if len(crumbs) != 1:
                raise ToolError(f"Breadcrumb {label!r} matched {len(crumbs)} links.", o.diagnose())
        if not crumbs:
            raise ToolError("No breadcrumb to go back to.", o.diagnose())
        o.shot(f"Open breadcrumb {norm(crumbs[-1].inner_text())}", [crumbs[-1]])
        o._click_target(crumbs[-1])
        o._wait_view()

    def debug(self, enabled=True):
        """Set the web client's developer mode on the current Odoo URL."""
        o = self.o
        self._clean_navigation()
        parsed = urlsplit(o.page.url)
        query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key != "debug"]
        query.append(("debug", "1" if enabled else "0"))
        o.page.goto(urlunsplit(parsed._replace(query=urlencode(query))), wait_until="domcontentloaded", timeout=30000)
        o.page.locator(".o_main_navbar").first.wait_for(timeout=10000)
        o.settle()
        if bool(o.visible(DEBUG, o.page, timeout=0)) != enabled:
            raise ToolError(f"Odoo did not enter the requested developer mode ({enabled}).", o.diagnose())

    def _clean_navigation(self):
        o = self.o
        if o.scope() is not o.page or o.visible(".o_form_dirty", o.page, timeout=0):
            raise ToolError("Navigation requires the main screen without an open dialog or unsaved form.", o.diagnose())

    def _company_button(self):
        o = self.o
        buttons = o.visible(COMPANY, o.page)
        if len(buttons) != 1:
            raise ToolError("The navbar has no unique company switcher.", o.diagnose())
        return buttons[0]

    def current_company(self):
        """Return the active company displayed in the navbar."""
        button = self._company_button()
        return norm(button.get_attribute("title") or button.inner_text())

    def _company_items(self):
        o = self.o
        button = self._company_button()
        if not button.is_enabled():
            return []
        if button.get_attribute("aria-expanded") != "true":
            o._click_target(button)
        return o.visible(COMPANY_ITEMS, o.page)

    def companies(self):
        """List displayed company names and their selection states."""
        items = self._company_items()
        if not items:
            return [{"name": self.current_company(), "selected": True, "active": True}]
        try:
            result = []
            for item in items:
                box = item.locator("[role=menuitemcheckbox]")
                result.append({"name": norm(box.get_attribute("aria-label")),
                               "selected": box.get_attribute("aria-checked") == "true",
                               "active": item.locator(".log_into").get_attribute("aria-pressed") == "true"})
            return result
        finally:
            button = self._company_button()
            if button.get_attribute("aria-expanded") == "true":
                self.o._click_target(button)

    def set_companies(self, names):
        """Use exactly the requested company names in the standard company selector."""
        self._clean_navigation()
        o = self.o
        wanted = {norm(name) for name in names}
        if not wanted or "" in wanted:
            raise ToolError("Provide one or more company names.")
        items = self._company_items()
        if not items:
            if wanted != {self.current_company()}:
                raise ToolError(f"The current profile cannot select {sorted(wanted)}.", o.diagnose())
            return
        controls = {}
        for item in items:
            checkbox = item.locator("[role=menuitemcheckbox]")
            name = norm(checkbox.get_attribute("aria-label"))
            if not name or name in controls:
                raise ToolError(f"Company name {name!r} is ambiguous.", o.diagnose())
            controls[name] = (checkbox, "disabled" in (item.get_attribute("class") or "").split())
        if not wanted.issubset(name for name, (_, disabled) in controls.items() if not disabled):
            raise ToolError(f"The current profile cannot select {sorted(wanted)}.", o.diagnose())
        for selected in (True, False):
            for name, (box, disabled) in controls.items():
                if not disabled and (name in wanted) == selected and (box.get_attribute("aria-checked") == "true") != selected:
                    o._click_target(box)
        selected = {name for name, (box, _) in controls.items() if box.get_attribute("aria-checked") == "true"}
        if selected != wanted:
            raise ToolError(f"Odoo is proposing {sorted(selected)} instead of {sorted(wanted)}.", o.diagnose())
        buttons = o.visible(".o_switch_company_menu_buttons .btn-primary", o.page, timeout=0)
        if len(buttons) == 1:
            o.shot(f"Confirm company selection {sorted(wanted)}", buttons)
            o._click_target(buttons[0])
            o.settle()
        elif buttons:
            raise ToolError("The company menu has multiple confirmation controls.", o.diagnose())
        actual = {item["name"] for item in self.companies() if item["selected"]}
        if actual != wanted:
            raise ToolError(f"Odoo selected {sorted(actual)} instead of {sorted(wanted)}.", o.diagnose())

    def use_company(self, name):
        """Switch the active company by exact visible name."""
        from playwright.sync_api import expect

        o = self.o
        self._clean_navigation()
        if self.current_company() == norm(name):
            return
        matches = [item for item in self._company_items()
                   if norm(item.locator(".company_label").inner_text()) == norm(name)]
        if len(matches) != 1 or "disabled" in (matches[0].get_attribute("class") or "").split():
            raise ToolError(f"Company {name!r} is unavailable or ambiguous.", o.diagnose())
        control = matches[0].locator(".log_into:visible")
        o.shot(f"Switch company to {name}", [control])
        o._click_target(control)
        expect(o.page.locator(f"{COMPANY}:visible")).to_have_attribute("title", norm(name), timeout=10000)
        o.settle()

    def _menu_match(self, selector, label):
        o = self.o
        candidates = o.visible(selector, o.page, timeout=0)
        matches = [item for item in candidates if norm(item.inner_text()) == label]
        if len(matches) > 1:
            raise ToolError(f"Found {len(matches)} navigation items named {label!r}.", o.diagnose())
        return matches

    def _menu_path(self, path):
        """Reveal an exact menu path without activating its last item."""
        o = self.o
        self._clean_navigation()
        parts = [norm(part) for part in path.split("/") if norm(part)]
        if not parts:
            raise ToolError("Provide an application and optional menu path.")
        nav = o.visible(".o_navbar_apps_menu button, .o_menu_toggle", o.page)
        if len(nav) != 1:
            raise ToolError("The navbar has no unique application menu.", o.diagnose())
        if nav[0].get_attribute("aria-expanded") != "true":
            o._click_target(nav[0])
        app = self._menu_match(".o_app", parts[0])
        if not app or len(parts) == 1:
            return app
        o._click_target(app[0])
        o.settle()
        for part in parts[1:-1]:
            branch = self._menu_match(MENU_ITEMS, part)
            if not branch:
                return []
            o._click_target(branch[0])
            o.settle()
        return self._menu_match(MENU_ITEMS, parts[-1])
