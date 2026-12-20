"""Case-oriented Markdown tables for cached Odoo views."""
import re

_FALSE = (None, False, "", "0", "False", "false")
_TRUE = (True, "1", "True", "true")


def _cell(text):
    return " ".join(str(text).split()).replace("|", r"\|")


def table(headers, rows):
    def line(values):
        return "| " + " | ".join(_cell(value) for value in values) + " |"
    return [line(headers), line(["---"] * len(headers)), *(line(row) for row in rows)]


def _flags(field, show_options=True):
    flags = []
    for mod, label in (("required", "required"), ("readonly", "read-only"), ("invisible", "hidden")):
        value = field.get(mod)
        if value in _TRUE:
            flags.append(label)
        elif value not in _FALSE:
            flags.append(f"{label} if `{value}`")
    if field.get("domain") and field["domain"] != "[]":
        flags.append(f"choices limited by `{field['domain']}`")
    options = ", ".join(f"{key}={label}" for key, label in (field.get("selection", [])[:12] if show_options else []))
    if options:
        flags.append(f"options: {options}")
    return ", ".join(flags) or "-"


def _tab_fields(notebooks, path):
    for number, notebook in enumerate(notebooks, 1):
        name = notebook.get("label") or notebook.get("name")
        base = f"{path} / {name or f'Notebook {number}'}" if name or len(notebooks) > 1 else path
        for page in notebook["pages"]:
            label = page.get("label") or page.get("name") or "Tab"
            key = page.get("name")
            location = f"{base} / {label}" + (f" [{key}]" if key and key != label else "")
            yield from ((location, field) for field in page["fields"])
            yield from _tab_fields(page.get("notebooks", []), location)


def _places(view, path):
    tabs = list(_tab_fields(view.get("notebooks", []), path))
    main = view.get("main_fields")
    if main is None:
        # Older snapshots kept merged fields and tab occurrences, without top-level positions.
        tab_names = {field["name"] for _, field in tabs}
        main = [field for field in view["fields"] if field["name"] not in tab_names]
    yield from ((path, field) for field in main)
    yield from tabs


def _matches(name, label, focus):
    for word in {name.casefold(), label.casefold()} - {""}:
        if word in focus or any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", phrase)
                                for phrase in focus if " " in phrase):
            return True
    return False


def _field_rows(views, visible, mentioned, *, full=False):
    rows, controls = {}, {}
    main_names = {f["name"] for view in views.values() for f in view["fields"]}
    main_labels = {f["label"].casefold() for view in views.values() for f in view["fields"]}

    def add(view, path, prefix="", parent_match=False):
        merged = {f["name"]: f for f in view["fields"]}
        for position, (location, f) in enumerate(_places(view, path)):
            name = prefix + f["name"]
            label = f["label"]
            shadowed = bool(prefix and not parent_match and
                            (f["name"] in main_names or label.casefold() in main_labels))
            named = _matches(name, "" if shadowed else label, mentioned)
            if not shadowed and f.get("selection"):
                named = named or any(_matches("", option, mentioned) for _, option in f["selection"])
            if not shadowed and prefix:
                named = named or _matches(f["name"], "", mentioned)
            form = path.startswith("Form")
            initial = (not prefix and form and visible is not None and f.get("invisible") == merged[f["name"]].get("invisible"))
            shown = initial and f["name"] in visible
            required = f.get("required") not in _FALSE
            if named:
                priority = 0
            elif form and required and (not prefix or parent_match) and (
                    f["required"] in _TRUE or shown or visible is None or parent_match):
                priority = 1
            elif form and not prefix and f.get("selection") and f.get("invisible") not in _TRUE:
                priority = 2
            elif parent_match and f.get("invisible") not in _TRUE and position < 6:
                priority = 2
            elif path in ("List", "Search") and position < 8:
                priority = 3
            elif not mentioned:
                priority = 4 if f.get("invisible") in _FALSE else 5
            elif shown and position < 8:
                priority = 4
            else:
                for kind, child in (f.get("subviews") or {}).items():
                    add(child, f"{location} / {label} {kind}", name + ".", named)
                continue
            place = location + (" (New)" if shown else "")
            type_ = f["type"] + (f" -> {f['relation']}" if f.get("relation") else "")
            key = (name, label, type_, _flags(f, False), _flags(f))
            item = rows.setdefault(key, {"places": [], "priority": priority})
            if place not in item["places"]:
                item["places"].append(place)
            item["priority"] = min(priority, item["priority"])
            embedded = f.get("subviews") or {}
            if "kanban" in embedded:
                controls.setdefault((location, name), (
                    name, f.get("add_label") or "Add card", location,
                    f"Kanban add dialog: o.form.lines.add({name!r}, ...), o.form.lines.cards({name!r}) and o.expect_line"))
            for kind, child in embedded.items():
                add(child, f"{location} / {label} {kind}", name + ".", named)

    for view_name, view in views.items():
        add(view, view_name.title())
    ordered = sorted(rows.items(), key=lambda item: item[1]["priority"])
    selected = []
    for key, item in ordered:
        if not full and len(selected) >= (32 if mentioned else 55) and item["priority"] > 0:
            break
        name, label, type_, flags, full_flags = key
        selected.append((name, label, type_, ", ".join(item["places"]),
                         full_flags if full or item["priority"] == 0 or not mentioned else flags))
    return selected, list(controls.values())


def describe(scr, mention=(), same_form_as=None, *, full=False):
    """Show one row per field and modifier set, with its UI locations."""
    lang = scr.get("lang")
    view_modes = scr.get("view_modes") or []
    default_view = scr.get("default_view") or (view_modes[0] if view_modes else None)
    view_info = (f", opens in {default_view}"
                 + (f" ({', '.join(view_modes)})" if len(view_modes) > 1 else "")) if default_view else ""
    lines = [f"## Screen {scr['name']} (action {scr['xmlid']}, model {scr['model']}"
             + view_info
             + (f", lang {lang}" if lang else "") + ")"
             + (f"; form layout shared with {same_form_as!r}" if same_form_as else "")]
    views = {name: view for name, view in scr["views"].items() if name != "form" or not same_form_as}
    restrictions = [f"{name.title()}: " + ", ".join(f"{k}={v}" for k, v in (view.get("attrs") or {}).items() if str(v).lower() in ("0", "false"))
                    for name, view in views.items() if any(str(v).lower() in ("0", "false") for v in (view.get("attrs") or {}).values())]
    if restrictions:
        lines.extend(["", "View restrictions: " + " | ".join(restrictions)])
    visible = scr.get("new_visible")
    rows, controls = _field_rows(views, set(visible) if visible is not None else None,
                                  {m.casefold() for m in mention if m}, full=full)
    if rows:
        if visible is not None and "form" in views:
            lines.extend(["", "New marks fields visible in the cached initial form."])
        lines.extend(["", *table(("Field", "Label", "Type", "Location", "Flags / domain"), rows)])
    for name, view in views.items():
        controls.extend((b.get("action") or (b["name"] if not b["name"].isdigit() else "click by label"),
                         b["label"], name.title(),
                         f"hidden if `{b['invisible']}`" if b["invisible"] not in _FALSE else "-")
                        for b in view["buttons"] if b["name"])
        flist = view["filters"] if full else view["filters"][:25]
        controls.extend((f["name"], f["label"], "Search", "Group by" if f["group_by"] else "Filter")
                        for f in flist if f["label"])
    if controls:
        lines.extend(["", *table(("Control", "Label", "Location", "Condition / usage"), controls)])
    return "\n".join(lines)
