"""Analyze cases, business evidence and approved setup before execution."""
from pathlib import Path

from . import OqaError, store, workspace
from .agents import host
from .odoo import sitemap

PROMPTS = Path(__file__).parent / "agents" / "prompts"
BATCH = 3
PARALLEL = 4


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


def _rpc_setup_problems(item, *, use_ui=False):
    tested = {tuple(t) for t in item.get("under_test", []) if len(t) == 2}
    problems = []
    for entry in item.get("setup", []):
        if entry.get("via") != "rpc":
            continue
        model, op = entry.get("model"), entry.get("op")
        if not model or not op or op == "*" or (model, op) in tested or (model, "*") in tested:
            if use_ui:
                entry["via"] = "ui"
            elif not model or not op or op == "*":
                problems.append("setup over RPC needs an exact model and operation")
            else:
                problems.append(f"setup over RPC on what the case checks ({model} {op}): must be done on screen")
    return problems


def check(item, raw, refs, actions, *, generated=False):
    """Problems a human must see: quotes that are not in their source, unknown screens, RPC setup on what is checked."""
    problems = []
    ref_text = _norm(" ".join(r["text"] for r in refs))
    tc_text = _norm(" ".join(str(raw.get(k, "")) for k in ("title", "precondition", "steps", "expected", "data")))
    if generated:
        sources = {"bd": ref_text, "testcase": tc_text}
        item["questions"] = list(dict.fromkeys(q["question"].strip() for q in (item.get("questions") or [])
            if isinstance(q, dict) and isinstance(q.get("question"), str) and q["question"].strip()
            and q.get("source") in ("bd", "testcase") and (q["source"] == "bd" or any(
                term in _norm(q.get("quote")) for term in (" bd", "bd ", "business design", "đặc tả", "業務設計")))
            and _norm(q.get("quote")) and _norm(q["quote"]) in sources.get(q.get("source"), "")))
        if item.get("verdict") != "skip":
            item["verdict"] = "needs_info" if item["questions"] else "ready"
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
    return problems + _rpc_setup_problems(item, use_ui=generated)


def run(sid, *, ask=host.ask, log_dir=None, only=None):
    sess = store.session(sid)
    ws = workspace.load(sess["ws"])
    data = sess["data"]
    profile = data.get("profile") or next(iter(ws["profiles"]), "admin")
    smap = sitemap.load(sess["ws"], profile) or {"actions": [], "version": "?"}
    refs = read_refs(data.get("refs"))
    folder = Path(data["files_dir"]) if data.get("files_dir") else None
    files = ", ".join(sorted(p.name for p in folder.iterdir() if p.is_file())[:40]) if folder and folder.is_dir() else ""
    knowledge = "\n".join(f"- [{k['model'] or k['screen']}] {k['text']}" for k in store.knowledge(sess["ws"], "approved")) or "(none)"
    template = (PROMPTS / "analyze.md").read_text(encoding="utf-8")
    todo = [c for c in store.cases(sid) if c["selected"] and (only is None or c["id"] in only)]
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]

    def one(batch):
        cases_text = "\n\n".join(
            f"### {c['id']}\nTitle: {c['raw'].get('title')}\nRole: {c['raw'].get('role')}\nPrecondition: {c['raw'].get('precondition')}\n"
            f"Steps:\n{c['raw'].get('steps')}\nExpected:\n{c['raw'].get('expected')}\nData: {c['raw'].get('data')}" for c in batch)
        prompt = (template.replace("{profiles}", ", ".join(ws["profiles"])).replace("{version}", str(smap.get("version")))
                  .replace("{actions}", sitemap.action_list(smap) or "(sitemap not built)").replace("{knowledge}", knowledge)
                  .replace("{refs}", "\n\n".join(f"### {r['name']}\n{r['text'][:40000]}" for r in refs) or "(none registered)")
                  .replace("{cases}", cases_text).replace("{files}", files or "(none supplied)"))
        try:
            answer = host.extract_json(ask("analyze", prompt, log_dir=log_dir))
        except host.HostError as e:                        # one failed batch does not stop the others
            for c in batch:
                store.update_case(sid, c["id"], status="ANALYSIS_MISSING")
                store.event(sid, "analysis_error", c["id"], {"error": str(e)[:300]})
            return
        if isinstance(answer, dict):
            answer = [answer]
        by_id = {a.get("id"): a for a in answer if isinstance(a, dict)}
        for c in batch:
            item = by_id.get(c["id"])
            if not item:
                store.update_case(sid, c["id"], status="ANALYSIS_MISSING")
                continue
            item["problems"] = check(item, c["raw"], refs, smap.get("actions", []), generated=True)
            item.pop("answers", None)
            if item.get("conflicts"):
                item.setdefault("decisions", {})
            store.update_case(sid, c["id"], analysis=item, status="REVIEW")
            store.event(sid, "analyzed", c["id"], {"verdict": item.get("verdict"), "problems": item["problems"]})

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:        # batches in parallel: 10 cases take one agent call's time
        list(pool.map(one, batches))
    store.set_phase(sid, "REVIEW")


def ready_to_confirm(sid):
    return _review_blockers(store.cases(sid))


def _review_blockers(cases):
    reasons = []
    for c in cases:
        if not c["selected"]:
            continue
        a = c["analysis"]
        if not a:
            reasons.append(f"{c['id']}: no analysis")
            continue
        if a.get("verdict") != "skip":
            reasons.extend(f"{c['id']}: {problem}" for problem in _rpc_setup_problems(a))
        open_conflicts = [k for k in range(len(a.get("conflicts", []))) if str(k) not in (a.get("decisions") or {})]
        if open_conflicts:
            reasons.append(f"{c['id']}: {len(open_conflicts)} BD/testcase conflict(s) need a choice")
        if a.get("verdict") == "needs_info":
            questions = a.get("questions") or []
            answers = a.get("answers") or {}
            missing = sum(not (answers.get(q) or "").strip() for q in set(questions))
            if missing:
                reasons.append(f"{c['id']}: còn {missing} câu hỏi chưa trả lời")
            elif not questions:
                reasons.append(f"{c['id']}: cần bổ sung yêu cầu làm rõ trong phân tích")
    return reasons


def strategy_hash(sid):
    return _strategy_hash(store.cases(sid))


def _strategy_hash(cases):
    import hashlib
    import json
    payload = [(c["id"], c["analysis"]) for c in cases if c["selected"]]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def require_confirmed(sid):
    session = store.session(sid)
    if not session or session["data"].get("confirmed") != strategy_hash(sid):
        raise OqaError("Confirm the current testcase plan before executing it.")
    return session


def confirm(sid, sha, by="user"):
    def validate(cases):
        reasons = _review_blockers(cases)
        if reasons:
            raise OqaError("Cannot confirm yet: " + "; ".join(reasons))
        if sha != _strategy_hash(cases):
            raise OqaError("The analysis changed since you looked at it: reload and confirm again.")

    store.confirm_review(sid, sha, by, validate)
