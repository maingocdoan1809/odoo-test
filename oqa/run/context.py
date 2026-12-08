"""The package of knowledge a case agent receives (PLAN.md §3): steps, rules, screens and lessons, in one file."""
import json
from pathlib import Path

from .. import paths, store
from ..odoo import catalog, meta, sitemap

CONTEXT_CHARS = 32000         # ~8k tokens


def session_dir(sid):
    sess = store.session(sid)
    return paths.ws_dir(sess["ws"]) / "sessions" / sid


def case_dir(sid, cid):
    return session_dir(sid) / "cases" / cid.replace("!", "_").replace("/", "_")


def build_context(sid, c, rpc=None):
    sess = store.session(sid)
    ws = sess["ws"]
    a = c["analysis"] or {}
    profile = a.get("profile") or sess["data"].get("profile") or "admin"
    lines = [f"# Case {c['id']}: {c['raw'].get('title', '')}", f"Profile: {profile}", ""]
    if c["raw"].get("precondition"):
        lines += ["## Precondition (workbook)", c["raw"]["precondition"], ""]
    if a.get("answers"):
        lines.append("## Approved user clarifications")
        for question in a.get("questions") or []:
            answer = a["answers"].get(question)
            if answer:
                lines.extend([f"- Question: {question}", f"  Answer: {answer}"])
        lines.append("")
    lines.append("## Approved steps")
    decisions = a.get("decisions") or {}
    for s in a.get("steps", []):
        o = s.get("oracle") or {}
        lines.append(f"{s['n']}. {s.get('action', '')}\n   expected: {s.get('expected', '')}\n   basis: {o.get('source', '')} {o.get('ref', '')}: \"{o.get('quote', '')}\"")
        if s.get("database") is not None:
            lines.append(f"   database rows expected (PgAdmin): {json.dumps(s['database'], ensure_ascii=False)}")
    if a.get("conflicts"):
        lines.append("\n## User's choice on BD/testcase conflicts")
        for k, cf in enumerate(a["conflicts"]):
            lines.append(f"- step {cf.get('step')}: follow {decisions.get(str(k), '?')} (testcase: {cf.get('testcase')} | BD: {cf.get('bd')})")
    tested = a.get("under_test", [])
    lines.append("\n## What the testcase checks (do these on the screen)\n" + ("\n".join(f"- {m} {op}" for m, op in tested) or "- (see steps)"))
    for via, title in (("rpc", "Approved setup over RPC (only inside o.setup())"), ("ui", "Approved preparation on screen (perform before the first check)")):
        setup = [s for s in a.get("setup", []) if s.get("via") == via]
        if setup:
            lines += [f"\n## {title}", *[f"- {s.get('model', '')}.{s.get('op', '')}: {s.get('what')} ({s.get('why') or 'approved preparation'})" for s in setup]]
    if a.get("files"):
        lines.append("\n## Case files (data.file)\n" + "\n".join(f"- {f}" for f in a["files"]))
        supplied_dir = sess["data"].get("files_dir")
        supplied = {p.name.casefold() for p in Path(supplied_dir).iterdir() if p.is_file()} if supplied_dir and Path(supplied_dir).is_dir() else set()
        missing = [f for f in a["files"] if Path(f).name.casefold() not in supplied]
        if missing:
            lines.extend(["\n## Missing input files (tool preflight)", *(
                f"- Generate {name!r} from the approved testcase before step 1 with data.file({Path(name).name!r}, text=...) "
                "for CSV/TXT/JSON/XML/DOCX/XLSX. For XLSX you can also pass rows=[...]." for name in missing)])
    models = {m for m, _ in tested} | {s.get("model") for s in a.get("setup", [])}
    navigation = catalog.navigation_notes(sitemap.load(ws, profile) or {}, models, a.get("screens", []))
    if navigation:
        lines.extend(["\n## Relevant Odoo navigation", navigation])
    mention = set()
    for s in a.get("steps", []):
        mention |= set(w.strip("'\".,:;()") for w in (s.get("action", "") + " " + s.get("expected", "")).split())
    if rpc is not None:
        described = {}                       # two actions on one form view: describe the form once
        for x in a.get("screens", []):
            try:
                scr = sitemap.screen(rpc, ws, profile, x)
                form_key = (scr.get("model"), (scr["views"].get("form") or {}).get("id"))
                lines += ["", meta.describe(scr, mention, described.get(form_key) if form_key[1] else None)]
                described.setdefault(form_key, scr.get("name"))
            except Exception as e:
                lines += ["", f"## Screen {x}: cannot read ({e})"]
    know = [k for k in store.knowledge(ws, "approved") if not k["model"] or k["model"] in models or k["screen"] in a.get("screens", [])]
    if know:
        lines.append("\n## Known about this project\n" + "\n".join(f"- {k['text']}" for k in know[:30]))
    from .patterns import session_patterns
    pat = session_patterns(sid, screens=a.get("screens", []), models=models, exclude_case=c["id"])
    if pat:
        lines.append("\n## Verified patterns from earlier PASS cases on this screen\n" + pat)
    notes = [e for e in store.events(sid) if e["kind"] == "lesson"]
    if notes:
        lines.append("\n## Learned earlier in this session\n" + "\n".join(f"- {e['data'].get('text')}" for e in notes[-15:]))
    text = "\n".join(lines)
    text = text[:CONTEXT_CHARS] + "\n(cut: context limit)" if len(text) > CONTEXT_CHARS else text
    paths.write_text(case_dir(sid, c["id"]) / "context.md", text)
    return text


def failure_text(res, *, diagnosis=True):
    lines = [f"Verdict: {res['verdict']}", f"Error: {res.get('error')}"]
    if res.get("error_class"):
        lines.append(f"Error class: {res['error_class']}")
    for s in res.get("steps", []):
        lines.append(f"- step {s['n']} {s['status']}: {s.get('error', '')} checks={[c['detail'] for c in s.get('checks', [])]}"
                     + (f" (screen at the failure: {s['at']})" if s.get("at") else ""))
    failed = next((s["n"] for s in res.get("steps", []) if s.get("status") in ("FAIL", "ERROR")), None)
    moves = [f"  {c['name']} -> {c['at']}" for c in res.get("commands", []) if c.get("at") and c.get("step") == failed]
    if moves:
        lines.append(f"Where step {failed} took the browser (command -> screen after it):\n" + "\n".join(moves[-10:]))
    if diagnosis and res.get("diagnosis"):
        lines.append("Tool diagnosis:\n" + json.dumps(res["diagnosis"], ensure_ascii=False, indent=1)[:6000])
    return "\n".join(lines)
