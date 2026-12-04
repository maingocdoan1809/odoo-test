"""Notebook grouping in the Odoo view architecture, independent of field deduplication."""


class NotebookLayout:
    def __init__(self):
        self.notebooks = []
        self._notebooks = {}
        self._pages = {}

    def _enclosing_tab(self, parents):
        return next((self._pages[parent] for parent in reversed(parents) if parent in self._pages), None)

    def add(self, el, parents, invisible):
        name = el.get("name", "")
        label = el.get("string") or name
        if el.tag == "notebook":
            parent = self._enclosing_tab(parents)
            group = parent["notebooks"] if parent is not None else self.notebooks
            entry = {"name": name, "label": label, "invisible": invisible, "pages": []}
            group.append(entry)
            self._notebooks[el] = entry
        elif parents and parents[-1] in self._notebooks:
            entry = {"name": name, "label": label, "invisible": invisible, "fields": [], "notebooks": []}
            self._notebooks[parents[-1]]["pages"].append(entry)
            self._pages[el] = entry

    def field(self, parents, field):
        page = self._enclosing_tab(parents)
        if page is not None:
            page["fields"].append(field)


def describe_notebooks(notebooks, indent=""):
    for i, notebook in enumerate(notebooks, 1):
        name = notebook["name"]
        yield f"{indent}- Notebook {i}" + (f" ({name})" if name else "")
        for page in notebook["pages"]:
            details = f" [{page['name']}]" if page["name"] else ""
            if page["invisible"] not in (None, False, "", "0", "False", "false"):
                details += f" (hidden if `{page['invisible']}`)"
            fields = ", ".join(dict.fromkeys(f["name"] for f in page["fields"]))
            yield f'{indent}  - "{page["label"]}"{details}: {fields or "no direct fields"}'
            yield from describe_notebooks(page["notebooks"], indent + "    ")
