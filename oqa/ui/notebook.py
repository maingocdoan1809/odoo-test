"""Inspect and navigate the notebooks inside the active Odoo form or dialog."""
from ..odoo.access import page_gap
from .errors import SettingMissing, ToolError, norm

_TABS = """notebook => [...notebook.querySelectorAll('[role=tab], .o_notebook_headers .nav-link')]
    .flatMap((tab, index) => tab.closest('.o_notebook') === notebook && tab.getClientRects().length
        ? [{index, name: tab.getAttribute('name') || tab.dataset.name || '',
            label: tab.getAttribute('aria-label') || tab.innerText.trim(),
            active: tab.getAttribute('aria-selected') === 'true' || tab.classList.contains('active'),
            disabled: tab.disabled || tab.getAttribute('aria-disabled') === 'true' || tab.classList.contains('disabled')}]
        : [])"""
_SELECTOR = "[role=tab], .o_notebook_headers .nav-link"
_ACTIVE = "tab => tab.getAttribute('aria-selected') === 'true' || tab.classList.contains('active')"


class Notebook:
    def __init__(self, o):
        self.o = o

    def _groups(self):
        o = self.o
        groups = []
        for node in o.visible(".o_notebook", o.scope(), timeout=0):
            tabs = node.evaluate(_TABS, timeout=1500)
            if tabs:
                name = node.get_attribute("name", timeout=1500) or node.get_attribute("aria-label", timeout=1500) or ""
                groups.append((node, {"notebook": len(groups) + 1, "name": name, "tabs": tabs}))
        return groups

    def tabs(self):
        """List the currently visible notebook groups, their tabs, and the active tab of each group."""
        return [{**group, "tabs": [{k: v for k, v in tab.items() if k != "index"} for tab in group["tabs"]]}
                for _, group in self._groups()]

    def _explain_missing(self, name=None, label=None):
        o = self.o
        if getattr(o, "model", None) and (gap := page_gap(o.rpc, o.model, name=name, label=label)):
            raise SettingMissing(gap["message"], dependency=gap["dependency"])

    def open(self, *, name=None, label=None, notebook=None):
        """Open one tab by technical name or exact label.

        To disambiguate, use a notebook name, a known technical tab name in that
        notebook, or its current one-based index from tabs().
        """
        if bool(name) == bool(label):
            raise ToolError("Choose exactly one notebook tab name or label.")
        if notebook is not None and not (type(notebook) is int and notebook > 0 or isinstance(notebook, str) and notebook):
            raise ToolError("Notebook must be a name or a positive visible notebook index.")
        groups = self._groups()
        matches = []
        for node, group in groups:
            tabs = group["tabs"]
            if notebook is not None and notebook not in {group["name"], group["notebook"], *(tab["name"] for tab in tabs)}:
                continue
            for tab in tabs:
                matches_name = tab["name"] == name if name else norm(tab["label"]).casefold() == norm(label).casefold()
                if matches_name and not tab["disabled"]:
                    matches.append((node, tab, group["notebook"]))
        if len(matches) != 1:
            if not matches and notebook is None:
                self._explain_missing(name, label)
            choices = "; ".join(f'{group["notebook"]}: ' + ", ".join(tab["label"] for tab in group["tabs"])
                                for _, group in groups)
            raise ToolError(f"Found {len(matches)} enabled notebook tabs for {name or label!r}. Visible notebooks: {choices or 'none'}.",
                            self.o.diagnose())
        node, tab, index = matches[0]
        if not tab["active"]:
            target = node.locator(_SELECTOR).nth(tab["index"])
            self.o.shot(f'Open notebook {index}: {tab["label"]}', [target])
            self.o._click_target(target)
            self.o.settle()
            if not target.evaluate(_ACTIVE, timeout=1500):
                raise ToolError(f'Tab {tab["label"]!r} did not become active in notebook {index}.', self.o.diagnose())
        return {k: v for k, v in {**tab, "notebook": index, "active": True}.items() if k != "index"}

    def reveal(self, field):
        """Open the one tab of the form on screen that holds `field` (Odoo renders only the active tab). True if opened."""
        view = self.o._form_meta() or {}
        pages = []

        def walk(notebooks):
            for notebook in notebooks:
                for page in notebook["pages"]:
                    if any(f["name"] == field for f in page["fields"]):
                        pages.append(page)
                    walk(page["notebooks"])

        walk(view.get("notebooks") or [])
        if len(pages) != 1:
            return False
        try:
            self.open(**({"name": pages[0]["name"]} if pages[0]["name"] else {"label": pages[0]["label"]}))
        except ToolError:
            return False
        return True
