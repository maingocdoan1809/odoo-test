"""AI review of the testcases: quality scores, split steps with their basis (BD > testcase), what the case checks (under_test)
and what may be prepared over RPC (setup). The user reviews it on the dashboard before anything runs."""
from pathlib import Path

from . import OqaError, store, workspace
from .agents import host
from .odoo import sitemap

PROMPTS = Path(__file__).parent / "agents" / "prompts"
BATCH = 5


def read_refs(files):
    """Plain text of the reference documents (BD): .md/.txt as is, .xlsx cell text, .docx paragraphs, .pdf skipped with a note."""
    out = []
    for f in files or []:
        p = Path(f)
        try:
            if p.suffix.lower() in (".md", ".txt", ".csv", ".py", ".xml", ".json", ".rst"):
                text = p.read_text(encoding="utf-8-sig", errors="replace")
            elif p.suffix.lower() in (".xlsx", ".xlsm"):
                import openpyxl
                wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
                text = "\n".join(f"[{ws.title}] " + " | ".join(str(c) for c in row if c is not None)
                                 for ws in wb.worksheets for row in ws.iter_rows(values_only=True) if any(c is not None for c in row))
            elif p.suffix.lower() == ".docx":
                import zipfile
                import re
                xml = zipfile.ZipFile(p).read("word/document.xml").decode("utf-8", "replace")
                text = "\n".join(re.sub(r"<[^>]+>", "", para) for para in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S))
            else:
                text = f"(cannot read {p.suffix} yet)"
        except Exception as e:
            text = f"(unreadable: {e})"
        out.append({"name": p.name, "path": str(p), "text": text})
    return out


def _norm(s):
    return " ".join(str(s or "").split()).lower()


def check(item, raw, refs, actions):
    """Problems a human must see: quotes that are not in their source, unknown screens, RPC setup on what is checked."""
    problems = []
    ref_text = _norm(" ".join(r["text"] for r in refs))
    tc_text = _norm(" ".join(str(raw.get(k, "")) for k in ("title", "precondition", "steps", "expected", "data")))
    for s in item.get("steps", []):
        o = s.get("oracle") or {}
        q = _norm(o.get("quote"))
        if not q:
            problems.append(f"step {s.get('n')}: no quoted basis")
        elif o.get("source") == "bd" and q not in ref_text:
            problems.append(f"step {s.get('n')}: BD quote not found in the registered documents")
        elif o.get("source") == "testcase" and q not in tc_text:
            problems.append(f"step {s.get('n')}: testcase quote not found in the workbook text")
    known = {a["xmlid"] for a in actions}
    for x in item.get("screens", []):
        if known and x not in known:
            problems.append(f"screen {x} is not an action of this database")
    tested = {(m, op) for m, op in (tuple(t) for t in item.get("under_test", []) if len(t) == 2)}
    for st in item.get("setup", []):
        if st.get("via") == "rpc" and ((st.get("model"), st.get("op")) in tested or (st.get("model"), "*") in tested):
            problems.append(f"setup over RPC on what the case checks ({st.get('model')} {st.get('op')}): must be done on screen")
    return problems


def run(sid, *, ask=host.ask, log_dir=None):
    sess = store.session(sid)
    ws = workspace.load(sess["ws"])
    data = sess["data"]
    profile = data.get("profile") or next(iter(ws["profiles"]), "admin")
    smap = sitemap.load(sess["ws"], profile) or {"actions": [], "version": "?"}
    refs = read_refs(data.get("refs"))
    knowledge = "\n".join(f"- [{k['model'] or k['screen']}] {k['text']}" for k in store.knowledge(sess["ws"], "approved")) or "(none)"
    template = (PROMPTS / "analyze.md").read_text(encoding="utf-8")
    todo = [c for c in store.cases(sid) if c["selected"]]
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        cases_text = "\n\n".join(
            f"### {c['id']}\nTitle: {c['raw'].get('title')}\nRole: {c['raw'].get('role')}\nPrecondition: {c['raw'].get('precondition')}\n"
            f"Steps:\n{c['raw'].get('steps')}\nExpected:\n{c['raw'].get('expected')}\nData: {c['raw'].get('data')}" for c in batch)
        prompt = (template.replace("{profiles}", ", ".join(ws["profiles"])).replace("{version}", str(smap.get("version")))
                  .replace("{actions}", sitemap.action_list(smap) or "(sitemap not built)").replace("{knowledge}", knowledge)
                  .replace("{refs}", "\n\n".join(f"### {r['name']}\n{r['text'][:40000]}" for r in refs) or "(none registered)")
                  .replace("{cases}", cases_text))
        answer = host.extract_json(ask("analyze", prompt, log_dir=log_dir))
        if isinstance(answer, dict):
            answer = [answer]
        by_id = {a.get("id"): a for a in answer if isinstance(a, dict)}
        for c in batch:
            item = by_id.get(c["id"])
            if not item:
                store.update_case(sid, c["id"], status="ANALYSIS_MISSING")
                continue
            item["problems"] = check(item, c["raw"], refs, smap.get("actions", []))
            if item.get("conflicts"):
                item.setdefault("decisions", {})
            store.update_case(sid, c["id"], analysis=item, status="REVIEW")
            store.event(sid, "analyzed", c["id"], {"verdict": item.get("verdict"), "problems": item["problems"]})
    store.set_phase(sid, "REVIEW")


def ready_to_confirm(sid):
    """Reasons the strategy cannot be confirmed yet (unanswered conflicts, cases without analysis)."""
    reasons = []
    for c in store.cases(sid):
        if not c["selected"]:
            continue
        a = c["analysis"]
        if not a:
            reasons.append(f"{c['id']}: no analysis")
            continue
        open_conflicts = [k for k in range(len(a.get("conflicts", []))) if str(k) not in (a.get("decisions") or {})]
        if open_conflicts:
            reasons.append(f"{c['id']}: {len(open_conflicts)} BD/testcase conflict(s) need a choice")
    return reasons


def strategy_hash(sid):
    import hashlib
    import json
    payload = [(c["id"], c["analysis"]) for c in store.cases(sid) if c["selected"]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def confirm(sid, sha, by="user"):
    reasons = ready_to_confirm(sid)
    if reasons:
        raise OqaError("Cannot confirm yet: " + "; ".join(reasons))
    if sha != strategy_hash(sid):
        raise OqaError("The analysis changed since you looked at it: reload and confirm again.")
    store.update_session_data(sid, confirmed=sha, confirmed_by=by)
    for c in store.cases(sid):
        if c["selected"]:
            v = (c["analysis"] or {}).get("verdict")
            store.update_case(sid, c["id"], status="QUEUED" if v != "skip" else "SKIPPED", verdict=None if v != "skip" else "SKIPPED")
    store.set_phase(sid, "RUN")
    store.event(sid, "confirmed", data={"sha": sha, "by": by})
