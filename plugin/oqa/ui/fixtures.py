"""Setup records reused across the repair attempts of one case run, so a repair does not leave a new partner and product behind.

- Labels of data.key(...) that feed o.setup() keep one value for the whole case run; labels first used in the steps
  stay unique per attempt (a record the step creates on screen must not meet the one of an earlier attempt).
- A setup record is reused only when it still exists and nothing wrote to it after its creation. Otherwise it is created again.
- The background replay never gets a cache: it proves the script with fresh data (PLAN.md §5).
"""
import ast
import json
from pathlib import Path


def _key_label(node):
    if (isinstance(node, ast.Call) and ast.unparse(node.func) == "data.key" and node.args
            and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
        return node.args[0].value
    return None


def stable_labels(source):
    """data.key labels used inside `with o.setup():`, directly or through a variable assigned from data.key."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    assigned = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            label = _key_label(node.value)
            if label is not None:
                assigned[node.targets[0].id] = label
    labels = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.With) and any(ast.unparse(item.context_expr) == "o.setup()" for item in node.items):
            for inner in ast.walk(node):
                label = _key_label(inner)
                if label is not None:
                    labels.add(label)
                elif isinstance(inner, ast.Name) and inner.id in assigned:
                    labels.add(assigned[inner.id])
    return labels


class FixtureCache:
    def __init__(self, path, rpc):
        self.path, self.rpc = Path(path), rpc
        try:
            self.entries = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.entries = {}

    @staticmethod
    def signature(model, vals):
        return json.dumps([model, vals], sort_keys=True, default=str, ensure_ascii=False)

    def find(self, model, vals):
        """Id of an untouched record an earlier attempt created with the same values, else None."""
        rid = self.entries.get(self.signature(model, vals))
        if not rid:
            return None
        try:
            rows = self.rpc.search_read(model, [["id", "=", rid]], ["create_date", "write_date"], limit=1)
        except Exception:
            return None
        return rid if rows and rows[0].get("write_date") == rows[0].get("create_date") else None

    def remember(self, model, vals, rid):
        self.entries[self.signature(model, vals)] = rid
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.entries, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
