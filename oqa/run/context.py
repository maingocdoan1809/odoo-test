"""The package of knowledge a case agent receives (PLAN.md §3): 3 pillars — Sitemap, topic-searched Knowledge, relevant BD."""
import json
from pathlib import Path

from .. import paths, store
from ..bd import slice as bd_slice
from ..odoo import catalog, meta, sitemap
from . import retrieval

CONTEXT_CHARS = 32000         # ~8k tokens
SITEMAP_BUDGET = 10000
BD_BUDGET = 10000
KNOWLEDGE_BUDGET = 6000


def session_dir(sid):
    sess = store.session(sid)
    return paths.ws_dir(sess["ws"]) / "sessions" / sid


def case_dir(sid, cid):
    return session_dir(sid) / "cases" / cid.replace("!", "_").replace("/", "_")


def _case_query(c):
    a = c.get("analysis") or {}
    raw = c.get("raw") or {}
    parts = [raw.get(k) for k in ("title", "precondition", "steps", "expected")]
    for s in a.get("steps", []):
        parts.extend([s.get("action"), s.get("expected"), (s.get("oracle") or {}).get("ref")])
    return " ".join(str(p) for p in parts if p)


def _i18n_notes(ws, models, mention, limit=25):
    i18n = sitemap.load_i18n(ws)
    if not i18n:
        return ""
    mlow = {w.lower() for w in mention if len(w) >= 2}
    rows = []
    for model in sorted(m for m in models if m in i18n):
        for fname, langs in i18n[model].items():
            if len(langs) < 2:
                continue
            vals = list(langs.values())
            if mlow and not (fname.lower() in mlow or any(any(w in v.lower() for w in mlow) for v in vals)):
                continue
            rows.append(f"- `{model}.{fname}`: " + " / ".join(f"{k}={v}" for k, v in sorted(langs.items())))
            if len(rows) >= limit:
                return "\n".join(rows)
    return "\n".join(rows)


def _case_header_lines(sess, c):
    a = c["analysis"] or {}
    profile = a.get("profile") or sess["data"].get("profile") or "admin"
    lines = [f"# Case {c['id']}: {c['raw'].get('title', '')}", f"Profile: {profile}", ""]
    screens = [screen for screen in a.get("screens", []) if isinstance(screen, str)]
    if screens:
        lines += ["Approved screen actions (XML IDs): " + ", ".join(screens), ""]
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
        for key, label in (("inputs", "inputs"), ("fields", "fields to verify"), ("buttons", "buttons"), ("hidden", "must be hidden")):
            values = [value for value in s[key] if isinstance(value, str)] if isinstance(s.get(key), list) else []
            if values:
                lines.append(f"   {label}: {', '.join(values)}")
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
            if via == "rpc" and (models := [s["model"] for s in setup if s.get("model") and s.get("op") == "create"]):
                lines.append("An approved create uses `data.create(" + repr(models[0])
                             + ", key='fixture', field=value)` inside `with o.setup():`. "
                             "Replace field/value with the approved fixture fields. Use data.key for its unique visible name.")
    if a.get("files"):
        lines.append("\n## Case files (data.file)\n" + "\n".join(f"- {f}" for f in a["files"]))
        supplied_dir = sess["data"].get("files_dir")
        supplied = {p.name.casefold() for p in Path(supplied_dir).iterdir() if p.is_file()} if supplied_dir and Path(supplied_dir).is_dir() else set()
        missing = [f for f in a["files"] if Path(f).name.casefold() not in supplied]
        if missing:
            lines.extend(["\n## Missing input files (tool preflight)", *(
                f"- Generate {name!r} from the approved testcase before step 1 with data.file({Path(name).name!r}, text=...) "
                "for CSV/TXT/JSON/XML/DOCX/XLSX. For XLSX you can also pass rows=[...]." for name in missing)])
    return lines, profile


def _pillar_lines(sid, ws, profile, models, screens, query_text, mention, rpc=None, exclude_case=None, sitemap_budget=SITEMAP_BUDGET):
    lines = []
    # Pillar 1: Sitemap (navigation + screen layouts + i18n labels)
    smap_parts = []
    cached = sitemap.load(ws, profile) or {}
    models = set(models) | {a["model"] for a in cached.get("actions", []) if a["xmlid"] in screens and a.get("model")}
    navigation = catalog.navigation_notes(cached, models, screens, include_related_views=False)
    if navigation:
        smap_parts.append("## Relevant Odoo navigation\n" + navigation)
    described = {}
    for x in screens:
        try:
            scr = sitemap.screen(rpc, ws, profile, x) if rpc is not None else cached.get("screens", {}).get(x)
            if not scr:
                continue
            form_key = (scr.get("model"), (scr["views"].get("form") or {}).get("id"), tuple(scr.get("new_visible") or ()))
            smap_parts.append(meta.describe(scr, mention, described.get(form_key) if form_key[1] else None))
            described.setdefault(form_key, scr.get("name"))
        except Exception as e:
            smap_parts.append(f"## Screen {x}: cannot read ({e})")
    i18n = _i18n_notes(ws, models, mention)
    if i18n:
        smap_parts.append("## Field labels across installed languages (i18n)\n" + i18n)
    if smap_parts:
        smap_text = "\n\n".join(smap_parts)
        if len(smap_text) > sitemap_budget:
            smap_text = smap_text[:sitemap_budget].rsplit("\n", 1)[0] + "\n\n(cut: sitemap budget)"
        lines.append("\n" + smap_text)

    # Give approved steps both UI metadata and their BD sources before optional workspace notes.
    bd_text = bd_slice.slice_for_case(ws, models, query_text, max_chars=BD_BUDGET)
    if bd_text:
        lines.append("\n## Relevant Basic Design (BD)\n" + bd_text)

    # Pillar 2: Knowledge (topic-searched approved lessons + Setup Recipes + verified PASS patterns)
    know_text = retrieval.search_knowledge(ws, models=models, screens=screens, query_text=query_text, max_chars=KNOWLEDGE_BUDGET)
    if know_text:
        lines.append("\n## Known about this project (topic-matched)\n" + know_text)
    from .patterns import session_patterns
    pat = session_patterns(sid, screens=screens, models=models, exclude_case=exclude_case)
    if pat:
        lines.append("\n## Verified patterns from earlier PASS cases on this screen\n" + pat)
    notes = [e for e in store.events(sid) if e["kind"] == "lesson"]
    if notes:
        lines.append("\n## Learned earlier in this session\n" + "\n".join(f"- {e['data'].get('text')}" for e in notes[-15:]))

    return lines


def build_context(sid, c, rpc=None, *, sitemap_budget=SITEMAP_BUDGET):
    sess = store.session(sid)
    ws = sess["ws"]
    a = c["analysis"] or {}
    lines, profile = _case_header_lines(sess, c)
    tested = a.get("under_test", [])
    models = {m for m, _ in tested} | {s.get("model") for s in a.get("setup", [])}
    screens = a.get("screens", [])
    query_text = _case_query(c)
    mention = set()
    for s in a.get("steps", []):
        mention.update(f for f in (s.get("fields") or []) if isinstance(f, str))
        mention.update(s.get(key) or "" for key in ("action", "expected"))
        mention |= set(w.strip("'\".,:;()") for w in (s.get("action", "") + " " + s.get("expected", "")).split())
    lines.extend(_pillar_lines(sid, ws, profile, models, screens, query_text, mention, rpc=rpc,
                               exclude_case=c["id"], sitemap_budget=sitemap_budget))
    text = "\n".join(lines)
    text = text[:CONTEXT_CHARS] + "\n(cut: context limit)" if len(text) > CONTEXT_CHARS else text
    paths.write_text(case_dir(sid, c["id"]) / "context.md", text)
    return text


def build_group_base_context(sid, group_id, cases, rpc=None):
    """Build the shared Sitemap + Knowledge + BD base context ONCE for a persistent group worker."""
    sess = store.session(sid)
    ws = sess["ws"]
    profile = next(((c.get("analysis") or {}).get("profile") for c in cases if (c.get("analysis") or {}).get("profile")), None) \
        or sess["data"].get("profile") or "admin"
    models, screens, mention, queries = set(), [], set(), []
    for c in cases:
        a = c.get("analysis") or {}
        models |= {m for m, _ in a.get("under_test", [])} | {s.get("model") for s in a.get("setup", [])}
        for sc in a.get("screens", []):
            if sc not in screens:
                screens.append(sc)
        q = _case_query(c)
        queries.append(q)
        mention.add(q)
        mention |= set(w.strip("'\".,:;()") for w in q.split())
    header = [f"# Group {group_id} shared context ({len(cases)} cases)", f"Profile: {profile}",
              "Queue: " + ", ".join(c["id"] for c in cases), ""]
    lines = header + _pillar_lines(sid, ws, profile, models, screens, " ".join(queries), mention, rpc=rpc)
    text = "\n".join(lines)
    return text[:CONTEXT_CHARS] + "\n(cut: context limit)" if len(text) > CONTEXT_CHARS else text


def build_case_delta_context(sid, c):
    """Compact per-case brief for a persistent group worker that already loaded the shared group context."""
    sess = store.session(sid)
    ws = sess["ws"]
    a = c.get("analysis") or {}
    lines, _ = _case_header_lines(sess, c)
    models = {m for m, _ in a.get("under_test", [])} | {s.get("model") for s in a.get("setup", [])}
    if not any(models) and a.get("screens"):
        cached = sitemap.load(ws, a.get("profile") or sess["data"].get("profile") or "admin") or {}
        models = {x["model"] for x in cached.get("actions", []) if x["xmlid"] in a["screens"] and x.get("model")}
    bd_extra = bd_slice.slice_for_case(ws, models, _case_query(c), max_chars=4000)
    if bd_extra:
        lines.append("\n## Case-specific BD slice\n" + bd_extra)
    text = "\n".join(lines)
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
    notes = [f"- step {f.get('step')} {f['code']} ({f['field']}): {f['message']}" for f in res.get("findings", [])[:12]]
    if notes:
        lines.append("Form simulation warnings (Odoo's own onchange and view, not failures; use them when they explain the error):\n" + "\n".join(notes))
    if diagnosis and res.get("diagnosis"):
        lines.append("Tool diagnosis:\n" + json.dumps(res["diagnosis"], ensure_ascii=False, indent=1)[:6000])
    return "\n".join(lines)
