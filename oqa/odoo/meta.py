"""Read Odoo view metadata and evaluate modifiers against current form values."""
import ast
import re
import xml.etree.ElementTree as ET

from .notebooks import NotebookLayout, describe_notebooks
from .view_notes import describe_field
from .rpc import RpcError, resolve_action_buttons

MODIFIERS = ("invisible", "readonly", "required", "column_invisible")


def literal_domain(expr):
    try:
        return ast.literal_eval(expr.strip()) if isinstance(expr, str) else expr
    except (SyntaxError, ValueError):
        return None


def domain_hint(expr, values, form):
    fields = {f["name"] for f in form} | values.keys()
    refs = re.findall(r"""(?<![\w'".])(?:parent\.)?[A-Za-z_]\w*(?![\w'"])""", str(expr))
    missing = sorted({name for name in refs if name.startswith("parent.") or (name in fields and not values.get(name))})
    return f"Check the fields referenced by the live domain: {', '.join(missing)}. Domain: {expr}." if missing else f"Odoo evaluates this domain with the current form and context: {expr}."


class Unknown(Exception):
    """The expression needs a value we do not have: the answer is unknown, not False."""


def _val(v):
    """Odoo client values: many2one [id, name] -> id; x2many list -> list of ids; False stays False."""
    if isinstance(v, (list, tuple)) and len(v) == 2 and isinstance(v[0], int) and isinstance(v[1], str):
        return v[0]
    return v


class _Eval(ast.NodeVisitor):
    def __init__(self, values, context=None, parent=None):
        self.values, self.context, self.parent = values, context or {}, parent or {}

    def run(self, expr):
        return self.visit(ast.parse(expr.strip(), mode="eval").body)

    def generic_visit(self, node):
        raise Unknown(type(node).__name__)

    def visit_Constant(self, node):
        return node.value

    def visit_Name(self, node):
        n = node.id
        if n in ("True", "False", "None"):
            return {"True": True, "False": False, "None": None}[n]
        if n == "context":
            return self.context
        if n == "parent":
            return self.parent
        if n in self.values:
            return _val(self.values[n])
        raise Unknown(n)

    def visit_Attribute(self, node):
        base = self.visit(node.value)
        if isinstance(base, dict):
            if node.attr in base:
                return _val(base[node.attr])
            raise Unknown(node.attr)
        raise Unknown(node.attr)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            base = self.visit(node.func.value)
            args = [self.visit(a) for a in node.args]
            if isinstance(base, dict):
                return base.get(*args)
        if isinstance(node.func, ast.Name) and node.func.id in ("bool", "len"):
            arg = self.visit(node.args[0])
            return bool(arg) if node.func.id == "bool" else len(arg or [])
        raise Unknown("call")

    def visit_List(self, node):
        return [self.visit(e) for e in node.elts]

    visit_Tuple = visit_List

    def visit_UnaryOp(self, node):
        v = self.visit(node.operand)
        if isinstance(node.op, ast.Not):
            return not v
        if isinstance(node.op, ast.USub):
            return -v
        raise Unknown("unary")

    def visit_BoolOp(self, node):
        unknown = False
        for e in node.values:
            try:
                v = self.visit(e)
            except Unknown:
                unknown = True
                continue
            if isinstance(node.op, ast.And) and not v:
                return False
            if isinstance(node.op, ast.Or) and v:
                return True
        if unknown:
            raise Unknown("boolop")
        return isinstance(node.op, ast.And)

    def visit_Compare(self, node):
        left = self.visit(node.left)
        for op, comp in zip(node.ops, node.comparators):
            right = self.visit(comp)
            ok = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
                  ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
                  ast.In: lambda a, b: a in (b or []), ast.NotIn: lambda a, b: a not in (b or []),
                  ast.Is: lambda a, b: a is b, ast.IsNot: lambda a, b: a is not b}[type(op)](left, right)
            if not ok:
                return False
            left = right
        return True

    def visit_IfExp(self, node):
        return self.visit(node.body) if self.visit(node.test) else self.visit(node.orelse)


def _domain_eval(domain, values):
    """Odoo <=16 `attrs` domains: [('state','=','draft'), '|', ...] in prefix notation."""
    def term(t):
        f, op, v = t
        x = _val(values[f]) if f in values else (_ for _ in ()).throw(Unknown(f))
        return {"=": x == v, "!=": x != v, "in": x in (v or []), "not in": x not in (v or []), ">": x > v, "<": x < v,
                ">=": x >= v, "<=": x <= v}.get(op, None)

    stack = []
    for item in reversed(domain):
        if item in ("&", "|"):
            a, b = stack.pop(), stack.pop()
            stack.append((a and b) if item == "&" else (a or b))
        elif item == "!":
            stack.append(not stack.pop())
        else:
            stack.append(term(item))
    return all(stack)


def evaluate(expr, values, context=None, parent=None):
    """True / False, or None when the expression depends on something unknown. Accepts 17+ expressions and <=16 domains."""
    if expr is None or expr == "":
        return False
    if isinstance(expr, bool):
        return expr
    text = str(expr).strip()
    if text in ("1", "True", "true"):
        return True
    if text in ("0", "False", "false"):
        return False
    try:
        if text.startswith("["):
            return bool(_domain_eval(ast.literal_eval(text), values))
        return bool(_Eval(values, context, parent).run(text))
    except (Unknown, KeyError, TypeError, SyntaxError, ValueError, IndexError):
        return None


def why(field, values, context=None):
    """Plain sentence: is this field usable now, and if not, which expression and which values stop it."""
    out = []
    for mod in ("invisible", "readonly"):
        expr = field.get(mod)
        state = evaluate(expr, values, context)
        if state is None and expr not in (None, False, "", "0", "False"):
            out.append(f"{field['name']} is {mod} when `{expr}` (could not evaluate it from the screen)")
        elif state:
            used = sorted(set(re.findall(r"[A-Za-z_]\w*", str(expr))) & set(values))
            vals = ", ".join(f"{k}={_val(values[k])!r}" for k in used)
            out.append(f"{field['name']} is {mod} because `{expr}`" + (f" ({vals})" if vals else ""))
    return "; ".join(out)


def _legacy_attrs(el):
    data = literal_domain(el.get("attrs") or "{}")
    return {k: str(v) for k, v in data.items() if k in MODIFIERS} if isinstance(data, dict) else {}


def _true(v):
    return v in (True, "1", "True", "true")


def _all(a, b):
    """Condition true only when both are true (a field shown in two places is hidden when both copies are)."""
    fa, fb = a in (False, None, "", "0", "False", "false"), b in (False, None, "", "0", "False", "false")
    if fa or fb:
        return False
    if _true(a):
        return b
    if _true(b):
        return a
    return a if a == b else f"({a}) and ({b})"


def parse_arch(arch, fields_info=None, view_type="form", *, related_fields=None):
    """{fields: [{name, label, type, required, readonly, invisible, widget, relation, selection}], buttons: [...], filters: [...]}"""
    fields_info = fields_info or {}
    root = ET.fromstring(arch) if isinstance(arch, str) else arch
    related_fields = related_fields or (lambda model: {})
    fields, buttons, filters, seen = [], [], [], {}
    layout = NotebookLayout()

    def hidden_by(parents):
        """Invisible conditions of the enclosing group/page/div: a field inside a hidden group is hidden too."""
        out = []
        for p in parents:
            if p.tag in ("field", "form", "list", "tree", "search", "kanban"):
                continue
            inv = p.get("invisible") or _legacy_attrs(p).get("invisible")
            if inv and inv not in ("0", "False", "false"):
                out.append(inv)
        return out

    def combine(own, outer):
        exprs = [e for e in [own] + outer if e and e not in (False, "0", "False", "false")]
        if not exprs:
            return own
        if any(e in (True, "1", "True", "true") for e in exprs):
            return "1"
        return exprs[0] if len(exprs) == 1 else " or ".join(f"({e})" for e in exprs)

    def walk(el, parents):
        if el.tag in ("notebook", "page"):
            layout.add(el, parents, combine(el.get("invisible", _legacy_attrs(el).get("invisible", False)), hidden_by(parents)))
        if el.tag == "field":
            name = el.get("name")
            info = fields_info.get(name, {})
            mods = _legacy_attrs(el)
            item = {"name": name, "label": el.get("string") or info.get("string") or name, "type": info.get("type", ""),
                    "relation": info.get("relation", ""), "widget": el.get("widget", ""), "domain": el.get("domain") or info.get("domain") or "",
                    "required": el.get("required", mods.get("required", info.get("required", False))),
                    "readonly": el.get("readonly", mods.get("readonly", info.get("readonly", False))),
                    "invisible": combine(el.get("invisible", mods.get("invisible", el.get("column_invisible", False))), hidden_by(parents))}
            if info.get("selection"):
                item["selection"] = info["selection"]
            if item["relation"] and item["type"] in ("one2many", "many2many"):
                subviews = {("list" if sub.tag == "tree" else sub.tag):
                            parse_arch(sub, related_fields(item["relation"]), sub.tag, related_fields=related_fields)
                            for sub in el if sub.tag in ("tree", "list", "form", "kanban")}
                if subviews:
                    item["subviews"] = subviews
                    if el.get("add-label"):
                        item["add_label"] = el.get("add-label")
            layout.field(parents, item)
            if name not in seen:
                fields.append(item)
                seen[name] = len(fields) - 1
            else:                                   # rendered several times: hidden only when every copy is hidden
                old = fields[seen[name]]
                merged = dict(old)
                if item.get("subviews"):
                    merged["subviews"] = {**item["subviews"], **old.get("subviews", {})}
                merged["invisible"] = _all(old["invisible"], item["invisible"])
                merged["readonly"] = _all(old["readonly"], item["readonly"])
                merged["required"] = old["required"] if _true(old["required"]) else item["required"] if _true(item["required"]) else (old["required"] or item["required"])
                fields[seen[name]] = merged
        elif el.tag == "button":
            buttons.append({"name": el.get("name", ""), "type": el.get("type", ""), "label": el.get("string") or el.get("title") or "",
                            "invisible": combine(el.get("invisible", _legacy_attrs(el).get("invisible", False)), hidden_by(parents))})
        elif el.tag == "filter":
            filters.append({"name": el.get("name", ""), "label": el.get("string", ""), "group_by": "group_by" in (el.get("context") or "")})
        if el.tag != "field":
            for child in el:
                walk(child, parents + [el])

    walk(root, [])
    return {"type": view_type, "fields": fields, "buttons": buttons, "filters": filters, "notebooks": layout.notebooks}


def action_defaults(action):
    """The default_* entries of a window action's context: what the New button starts a record with. A third of Odoo's window
    actions carry one (Invoices: default_move_type=out_invoice), and the form shown is another one without it."""
    try:
        tree = ast.parse(action.get("context") or "{}", mode="eval")
    except (SyntaxError, ValueError):
        return {}
    if not isinstance(tree.body, ast.Dict):
        return {}
    out = {}
    for key, value in zip(tree.body.keys, tree.body.values):
        try:
            name, literal = ast.literal_eval(key), ast.literal_eval(value)
        except (ValueError, SyntaxError, TypeError):          # uid, context_today(), active_id...: unknown here
            continue
        if isinstance(name, str) and name.startswith("default_"):
            out[name] = literal
    return out


def new_record_values(odoo, model, names, context):
    """What a record has when New opens, as the web client gets it: the action's default_* entries, then Odoo's own onchange
    for computed fields (has_active_pricelist, show_partner_bank_account...). default_get alone leaves those False, so every
    condition that reads one wrongly hides its field."""
    try:
        values = dict(odoo.call(model, "default_get", [names], {"context": context}) or {})
    except Exception:
        return {}
    try:
        answer = odoo.call(model, "onchange", [[], values, [], {name: {} for name in names}], {"context": context})
        values.update((answer or {}).get("value") or {})
    except Exception:                      # a model whose onchange refuses an empty record: keep the defaults
        pass
    return values


def screen(odoo, action_xmlid, *, include_model_fields_on_error=False):
    """Everything about one window action: model, its form/list/search views parsed."""
    action = odoo.action(action_xmlid)
    model = action.get("res_model")
    if not model:
        return {"xmlid": action_xmlid, "name": action.get("name"), "model": None, "views": {}}
    modes = [m for m in (action.get("view_mode") or "list,form").split(",") if m]
    modes = ["list" if m == "tree" else m for m in modes]
    wanted = [m for m in ("list", "form", "kanban") if m in modes] + ["search"]
    own = {("list" if t == "tree" else t): vid for vid, t in (action.get("views") or [])}     # the action's own views, not the model default
    if action.get("search_view_id"):
        own["search"] = action["search_view_id"][0] if isinstance(action["search_view_id"], list) else action["search_view_id"]
    old = bool(odoo.major and odoo.major < 17)
    pairs = [(own.get(m) or False, "tree" if old and m == "list" else m) for m in wanted]
    try:
        answer = odoo.get_views(model, pairs)
    except RpcError as error:
        if not include_model_fields_on_error:
            raise
        fields = [
            {**field, "name": name, "label": field.get("string") or name}
            for name, field in odoo.fields(model).items()
        ]
        return {"xmlid": action_xmlid, "name": action.get("name"), "model": model, "action_id": action["id"],
                "views": {}, "view_error": str(error), "model_fields": fields}
    info = odoo.fields(model)
    models = answer.get("models") or {}

    def related_fields(name):
        fields = models.get(name)
        if fields:
            return fields.get("fields", fields)
        try:
            return odoo.fields(name)
        except RpcError:
            return {}

    views = {}
    for vtype, view in (answer.get("views") or {}).items():
        try:
            views["list" if vtype == "tree" else vtype] = {
                **parse_arch(view["arch"], info, vtype, related_fields=related_fields), "id": view.get("id")}
        except ET.ParseError:
            continue
    new_visible = []
    resolve_action_buttons(odoo, [b for view in views.values() for b in view["buttons"]])
    form = views.get("form")
    if form:
        defaults = new_record_values(odoo, model, [f["name"] for f in form["fields"]], action_defaults(action))
        values = {f["name"]: defaults.get(f["name"], False) for f in form["fields"]}
        values["id"] = False
        new_visible = [f["name"] for f in form["fields"] if evaluate(f["invisible"], values) is False]
    return {"xmlid": action_xmlid, "name": action.get("name"), "model": model, "action_id": action["id"], "views": views,
            "new_visible": new_visible}


def describe(scr, mention=(), same_form_as=None):
    """Compact text for an agent's context: only fields named in the steps, required ones, conditional ones, and buttons."""
    lines = [f"## Screen {scr['name']} (action {scr['xmlid']}, model {scr['model']})"
             + (f": same form view as screen {same_form_as!r} above" if same_form_as else "")]
    form = None if same_form_as else scr["views"].get("form")
    if form and scr.get("new_visible") is not None:
        lab = {f["name"]: f["label"] for f in form["fields"]}
        shown = [n for n in scr["new_visible"] if n != "id"]
        lines.append("Not hidden when New opens, as the web client starts it (fields on other notebook tabs are listed with their tab below; "
                     "others appear when a field they depend on is set): "
                     + ", ".join(f"{n} \"{lab.get(n, n)}\"" for n in shown[:40]))
    if form:
        if form.get("notebooks"):
            lines.extend(["Notebooks and tab fields:", *describe_notebooks(form["notebooks"])])
        embedded, columns, seen = [], [], {}
        for f in form["fields"]:
            subviews = f.get("subviews") or {}
            if not subviews:
                continue
            kinds = list(subviews)
            hint = ""
            if "kanban" in kinds:
                add = f'"{f["add_label"]}"' if f.get("add_label") else "Add card"
                hint = (f" The {add} control opens a dialog. Use o.form.lines.add({f['name']!r}, ...) to fill it, "
                        f"o.form.lines.cards({f['name']!r}) to read card text, and o.expect_line for named card fields.")
            embedded.append(f"- {f['name']} is embedded as {', '.join(kinds)}.{hint}")
            for kind, view in subviews.items():
                for c in view["fields"]:
                    if _true(c.get("invisible")):
                        continue
                    desc = describe_field(c, f"{f['name']}.{c['name']}")
                    seen.setdefault(desc, []).append(kind)
        for desc, kinds in list(seen.items())[:60]:
            columns.append(f"{desc} | {', '.join(kinds)}")
        if embedded:
            lines.extend(["Embedded x2many fields (table.field | label | type | flags | subview):", *embedded, *columns])
        lines.append("Form fields (name | label | type | flags):")
        mentioned = {m.casefold() for m in mention}
        for f in form["fields"]:
            if ({f["name"].casefold(), f["label"].casefold()} & mentioned or
                    any(f.get(mod) not in (None, False, "", "0", "False", "false") for mod in MODIFIERS)):
                lines.append(describe_field(f))
        btns = [b for b in form["buttons"] if b["name"]]
        if btns:
            lines.append("Form buttons: " + ", ".join(
                f"{b.get('action') or (b['name'] if not b['name'].isdigit() else 'click by label')} \"{b['label']}\""
                + (f" (hidden if `{b['invisible']}`)" if b["invisible"] not in (False, "0") else "")
                for b in btns))
    lst = scr["views"].get("list")
    if lst:
        lines.append("List columns: " + ", ".join(f"{f['name']} \"{f['label']}\"" for f in lst["fields"][:25]))
    search = scr["views"].get("search")
    if search:
        lines.append("Search fields: " + ", ".join(f"{f['name']} \"{f['label']}\"" for f in search["fields"][:20]))
        flt = [f for f in search["filters"] if f["label"]]
        if flt:
            lines.append("Filters: " + ", ".join(("group by " if f["group_by"] else "") + f"\"{f['label']}\"" for f in flt[:25]))
    return "\n".join(lines)
