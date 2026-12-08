"""Extract concise, verified UI patterns from earlier PASS cases in the same session (Memory/Pattern layer)."""
import ast
from pathlib import Path

from .. import store


def _script_facts(script_path):
    """Pull verified o.open actions and checked field names from a passed script."""
    try:
        tree = ast.parse(Path(script_path).read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError):
        return set(), set()
    actions, fields = set(), set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = ast.unparse(node.func)
        if fn == "o.open" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            actions.add(node.args[0].value)
        if fn in {"o.expect_field", "o.expect_record_data", "o.expect_field_help", "o.form.set"}:
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                fields.add(node.args[0].value)
            for kw in node.keywords:
                if kw.arg and kw.arg not in {"equals", "contains", "matches", "mode"}:
                    fields.add(kw.arg)
    return actions, fields


def session_patterns(sid, *, screens=(), models=(), exclude_case=None, max_chars=1500):
    """Compact summary of verified actions, fields, and draft notes learned from passed cases on the same screen/model."""
    want_screens = set(screens or ())
    want_models = {m for m in (models or ()) if m}
    actions, fields, passed_ids = set(), set(), []
    for c in store.cases(sid):
        if c["id"] == exclude_case or c.get("verdict") != "PASS" or not c.get("script"):
            continue
        a = c.get("analysis") or {}
        c_screens = set(a.get("screens") or ())
        c_models = {m for m, _ in (a.get("under_test") or [])}
        if (want_screens and not (want_screens & c_screens)) and (want_models and not (want_models & c_models)):
            continue
        act, fld = _script_facts(c["script"])
        actions |= act
        fields |= fld
        passed_ids.append(c["id"])
    sess = store.session(sid)
    drafts = [k["text"] for k in store.knowledge(sess["ws"], "draft")
              if sid in (k.get("evidence") or "") and (not k["model"] or k["model"] in want_models or k["screen"] in want_screens)]
    lines = []
    if passed_ids:
        lines.append(f"- Earlier PASS cases on this screen: {', '.join(passed_ids[:8])}")
    if actions:
        lines.append(f"- Verified o.open actions: {', '.join(sorted(actions)[:12])}")
    if fields:
        lines.append(f"- Verified technical fields: {', '.join(sorted(fields)[:25])}")
    for note in drafts[:8]:
        lines.append(f"- Session note: {note}")
    text = "\n".join(lines)
    return text[:max_chars]


def case_knowledge_update(sid, cid, max_chars=2000):
    """Gather latest session patterns and workspace knowledge for a stalled or failing case."""
    c = store.case(sid, cid)
    sess = store.session(sid)
    if not c or not sess:
        return ""
    a = c.get("analysis") or {}
    screens = set(a.get("screens") or ())
    models = {m for m, _ in (a.get("under_test") or []) if m}
    parts = []
    pat = session_patterns(sid, screens=screens, models=models, exclude_case=cid, max_chars=max_chars // 2)
    if pat:
        parts.append(pat)
    seen = set(pat.splitlines()) if pat else set()
    for status in ("approved", "draft"):
        for k in store.knowledge(sess["ws"], status):
            km, ks = k.get("model") or "", k.get("screen") or ""
            if (km or ks) and not (km in models or ks in screens):
                continue
            if not km and not ks and status == "draft" and sid not in (k.get("evidence") or ""):
                continue
            line = f"- [{status}] {k['text']}"
            if line not in seen and f"- Session note: {k['text']}" not in seen:
                seen.add(line)
                parts.append(line)
    out = ""
    for part in parts:                                    # cut on whole entries, never mid-line
        if len(out) + len(part) + 1 > max_chars:
            break
        out += part + "\n"
    return out.rstrip("\n")
