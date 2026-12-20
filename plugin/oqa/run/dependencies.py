"""Plan workbook dependencies without executing the testcase scripts."""

import ast
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field


_PREVIOUS = re.compile(
    r"\b(?:(?:da\s+)?(?:hoan\s+(?:tat|thanh)|xong)\s+(?:buoc|case|testcase)\s+truoc"
    r"|(?:previous|preceding)\s+(?:step|case|test\s*case)\s+(?:(?:has\s+)?(?:been\s+)?)"
    r"(?:complete[ds]?|finished|passed)"
    r"|(?:complete[ds]?|finished|passed)\s+(?:the\s+)?(?:previous|preceding)\s+(?:step|case|test\s*case))\b"
)


def _requires_previous(case):
    text = str((case.get("raw") or {}).get("precondition") or "").casefold().replace("đ", "d")
    folded = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return bool(_PREVIOUS.search(folded))


def _literal_labels(script):
    if script is None:
        return set()
    try:
        tree = ast.parse(script.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, SyntaxError):
        return set()
    labels = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "data"
                and node.func.attr in {"key", "uniq"}):
            continue
        value = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "label"), None)
        if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value.strip():
            labels.add(value.value)
    return labels


@dataclass
class Dependency:
    root: str
    previous: str | None = None
    labels: set[str] = field(default_factory=set)
    required_labels: set[str] = field(default_factory=set)
    unresolved: bool = False


def plan(cases, script_for):
    """Use workbook order and the last case on the same sheet with the declared label."""
    if not any(_requires_previous(c) for c in cases):
        return {}
    seen = {}
    links = {}
    for case in cases:
        cid = case["id"]
        sheet = (case.get("raw") or {}).get("sheet")
        labels = _literal_labels(script_for(case))
        if _requires_previous(case):
            previous = {label: seen[sheet, label] for label in labels if (sheet, label) in seen}
            matches = set(previous.values())
            if len(matches) == 1:
                parent = matches.pop()
                parent_link = links.setdefault(parent, Dependency(root=parent))
                shared = set(previous)
                parent_link.labels.update(shared)
                links[cid] = Dependency(root=parent_link.root, previous=parent, labels=set(shared),
                                        required_labels=shared)
            else:
                links[cid] = Dependency(root=cid, unresolved=True)
        for label in labels:
            seen[sheet, label] = cid
    return links


def lanes(cases, links, parallel, default_profile):
    """Split a profile's workload into browser lanes without splitting a chain."""
    groups = defaultdict(list)
    roots = {}
    for case in cases:
        cid = case["id"]
        profile = (case.get("analysis") or {}).get("profile") or default_profile
        if cid in links:
            root = links[cid].root
            if root not in roots:
                roots[root] = []
                groups[profile].append(roots[root])
            roots[root].append(case)
        else:
            groups[profile].append([case])
    batches = []
    for units in groups.values():
        if all(len(unit) == 1 for unit in units):
            items = [unit[0] for unit in units]
            size = -(-len(items) // parallel)
            batches.extend(items[i:i + size] for i in range(0, len(items), size))
            continue
        lanes = [[] for _ in range(min(parallel, len(units)))]
        for unit in units:
            min(lanes, key=len).extend(unit)
        batches.extend(lanes)
    return batches
