import re
from pathlib import Path

from . import OqaError, store, workspace
from .bd import library as bd_library, manifest as bd_manifest, source as bd_source
from .odoo import catalog, sitemap

PROMPTS = Path(__file__).parent / "agents" / "prompts"
_BD_QUOTE_MISSING = "BD quote not found in the registered documents"


def read_refs(files, *, assets=None):
    out = []
    for f in files or []:
        p = Path(f)
        extras = {}
        try:
            if p.suffix.lower() in (".md", ".txt", ".csv", ".py", ".xml", ".json", ".rst"):
                text = p.read_text(encoding="utf-8-sig", errors="replace")
            elif p.suffix.lower() in bd_source.EXCEL:
                source = bd_source.load_workbook(p, assets)
                text = bd_source.active_text(source)
                extras["workbook"] = source
            elif p.suffix.lower() == ".docx":
                import zipfile
                xml = zipfile.ZipFile(p).read("word/document.xml").decode("utf-8", "replace")
                text = "\n".join(re.sub(r"<[^>]+>", "", para) for para in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S))
            else:
                text = f"(cannot read {p.suffix} yet)"
        except Exception as e:
            text = f"(unreadable: {e})"
        out.append({"name": p.name, "path": str(p), "text": text, **extras})
    return out


def _norm(s):
    return " ".join(str(s or "").split()).lower()


def _numbered_steps(raw):
    parts = [re.split(r"(?m)^[ \t]*(\d+)[.)][ \t]+", str(raw.get(key) or "").strip()) for key in ("steps", "expected")]
    numbers = parts[0][1::2]
    if not numbers or numbers != parts[1][1::2] or any(part[0] for part in parts) or len(set(numbers)) != len(numbers):
        return []
    return [{"n": int(n), "action": action.strip(), "expected": expected.strip(),
             "oracle": {"source": "testcase", "ref": raw.get("id"), "quote": expected.strip()}}
            for n, action, expected in zip(numbers, parts[0][2::2], parts[1][2::2])]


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


def normalize_intent(step):
    """Normalize technical field and control names and simple preconditions."""
    for key in ("fields", "inputs", "buttons", "hidden", "non_default_before"):
        names = [str(n).strip() for n in step.get(key) or [] if isinstance(n, (str, int)) and str(n).strip()] if isinstance(step.get(key), list) else []
        step.pop(key, None)
        if names:
            step[key] = list(dict.fromkeys(names))
    when = step.get("when")
    step.pop("when", None)
    if isinstance(when, dict):
        kept = {str(k).strip(): v for k, v in when.items() if str(k).strip() and isinstance(v, (str, int, float, bool))}
        if kept:
            step["when"] = kept


def check(item, raw, refs, actions, *, generated=False, library=None):
    problems = []
    ref_text = [_norm(r["text"]) for r in refs]
    def bd_quote(quote, ref):
        return any(quote in text for text in ref_text) or bool(library and library.has_quote(quote, ref))

    tc_text = _norm(" ".join(str(raw.get(k, "")) for k in ("title", "precondition", "steps", "expected", "data")))
    if generated:
        if not refs and library is None and not item.get("conflicts") and not any(s.get("database") is not None for s in item.get("steps", [])):
            numbered = _numbered_steps(raw)
            if numbered:
                steps = item.get("steps", [])
                for step in numbered:
                    matching = [s for s in steps if str(s.get("n")) == str(step["n"])
                                and all(_norm(s.get(key)) == _norm(step[key]) for key in ("action", "expected"))]
                    if len(matching) == 1:
                        step.update({key: matching[0][key] for key in ("fields", "inputs", "buttons", "hidden", "when", "non_default_before")
                                     if key in matching[0]})
                item["steps"] = numbered
        sources = {"bd", "testcase", "gap"}
        kept, dropped = [], []
        for q in item.get("questions") or []:
            text = q.get("question", "").strip() if isinstance(q, dict) and isinstance(q.get("question"), str) else ""
            quote, source = _norm(q.get("quote")) if isinstance(q, dict) else "", q.get("source") if isinstance(q, dict) else None
            if not text:
                reason = "not a question object {question, source, ref, quote}"
            elif source not in sources:
                reason = "source must be bd, testcase or gap"
            elif not quote or not (bd_quote(quote, q.get("ref")) if source == "bd" else quote in tc_text):
                reason = f"the quote is not in the {'BD' if source == 'bd' else 'testcase'} text"
            else:
                kept.append(text)
                continue
            dropped.append({"question": text or str(q)[:120], "reason": reason})
        item["questions"] = list(dict.fromkeys(kept))
        if dropped:
            item["dropped_questions"] = dropped
        else:
            item.pop("dropped_questions", None)
        if item.get("verdict") != "skip":
            item["verdict"] = "needs_info" if item["questions"] else "ready"
    for s in item.get("steps", []):
        normalize_intent(s)
        o = s.get("oracle") or {}
        q = _norm(o.get("quote"))
        if not q:
            problems.append(f"step {s.get('n')}: no quoted basis")
        elif o.get("source") == "bd" and not bd_quote(q, o.get("ref")):
            problems.append(f"step {s.get('n')}: {_BD_QUOTE_MISSING}")
        elif o.get("source") == "testcase" and q not in tc_text:
            problems.append(f"step {s.get('n')}: testcase quote not found in the workbook text")
    known = {a["xmlid"] for a in actions}
    for x in item.get("screens", []):
        if known and x not in known:
            problems.append(f"screen {x} is not an action of this database")
    return problems + _rpc_setup_problems(item, use_ui=generated)


def _ctx(sid):
    sess = store.session(sid)
    ws = workspace.load(sess["ws"])
    data = sess["data"]
    profile = data.get("profile") or next(iter(ws["profiles"]), "admin")
    folder = Path(data["files_dir"]) if data.get("files_dir") else None
    knowledge_dir = bd_manifest.knowledge_dir(sess["ws"])
    refs = read_refs(data.get("refs"), assets=knowledge_dir / "bd" / "media")
    seen = {str(Path(r["path"]).resolve()) for r in refs}
    for doc in bd_source.all_cached(sess["ws"]):
        if doc["path"] not in seen:
            refs.append({"name": doc["name"], "path": doc["path"], "text": bd_source.active_text(doc), "compact": True})
    # Include workspace compact BD docs (knowledge/bd/screens/*.md) so BD quotes validate against synced workspace BD too
    screens_dir = knowledge_dir / "bd" / "screens"
    if screens_dir.is_dir():
        manifest = bd_manifest.load_manifest(sess["ws"])
        for md in sorted(screens_dir.glob("*.md")):
            if str(md.resolve()) not in seen and bd_source.usable_compact(manifest, md.stem):
                refs.append({"name": md.name, "path": str(md), "text": md.read_text(encoding="utf-8-sig", errors="replace"), "compact": True})
    messages = bd_source.message_file(sess["ws"])
    if messages is not None and str(messages.resolve()) not in seen:
        refs.append({"name": messages.name, "path": str(messages),
                     "text": messages.read_text(encoding="utf-8-sig", errors="replace"), "compact": True})
    return {"ws": ws, "smap": sitemap.load(sess["ws"], profile) or {"actions": [], "version": "?"},
            "refs": refs, "bd_library": bd_library.configured(ws),
            "files": sorted(p.name for p in folder.iterdir() if p.is_file()) if folder and folder.is_dir() else [],
            "knowledge": "\n".join(f"- [{k['model'] or k['screen']}] {k['text']}" for k in store.knowledge(sess["ws"], "approved")) or "(none)",
            "template": (PROMPTS / "analyze.md").read_text(encoding="utf-8")}


def build_prompt(ctx, batch):
    from .bd import slice as bd_slice
    from .run import retrieval

    fields = ("title", "role", "precondition", "steps", "expected", "data")
    cases_text = "\n\n".join("\n".join([f"### {c['id']}", *(f"{key.title()}: {c['raw'][key]}" for key in fields if c["raw"].get(key))]) for c in batch)
    ws_name = ctx["ws"]["name"]
    lib = ctx.get("bd_library")
    actions = ctx["smap"].get("actions", [])
    matched_models = {a["model"] for a in sitemap.find(ctx["smap"], cases_text, limit=12) if a.get("model")}
    if lib:
        matched_models |= lib.match_models(actions, cases_text)
    navigation = catalog.navigation_notes(ctx["smap"], models=matched_models, text=cases_text)
    topic_know = retrieval.search_knowledge(ws_name, models=matched_models, query_text=cases_text, max_chars=6000) or ctx["knowledge"]
    knowledge = "\n\n".join(part for part in (topic_know, navigation) if part)
    raw_refs = [r for r in ctx["refs"] if not r.get("compact")]
    ref_parts = [bd_source.describe(r["workbook"], cases_text) if "workbook" in r
                 else f"### {r['name']}\n{r['text'][:40000]}" for r in raw_refs]
    if lib:
        # One bounded retrieval per case, so that a mixed batch doesn't reuse the first screen's rules.
        slices = []
        budget = 12000
        for i, c in enumerate(batch):
            if budget < 650:
                break
            raw = c["raw"]
            query = " ".join(str(raw.get(key, "")) for key in fields if raw.get(key))
            models = lib.match_models(actions, query)
            share = min(8000, max(650, budget // (len(batch) - i) - 60))
            text = bd_slice.slice_for_case(ws_name, models, query, max_chars=share, library=lib)
            if text:
                section = f"#### BD for case {c['id']}\n{text}"
                slices.append(section)
                budget -= len(section)
        ref_parts.extend(slices)
    else:
        bd_sliced = bd_slice.slice_for_case(ws_name, matched_models, cases_text, max_chars=12000)
        if bd_sliced:
            ref_parts.append(bd_sliced)
    return (ctx["template"].replace("{profiles}", ", ".join(ctx["ws"]["profiles"])).replace("{version}", str(ctx["smap"].get("version")))
            .replace("{actions}", sitemap.action_list(ctx["smap"]) or "(sitemap not built)").replace("{knowledge}", knowledge)
            .replace("{refs}", "\n\n".join(filter(None, ref_parts)) or "(none registered)")
            .replace("{cases}", cases_text).replace("{files}", ", ".join(ctx["files"][:40]) or "(none supplied)")), cases_text, navigation


def apply_answer(sid, ctx, batch, answer):
    """Store the analysis of `batch` (a list of case rows); returns the ids that got no usable item."""
    if isinstance(answer, dict):
        answer = [answer]
    by_id = {a.get("id"): a for a in answer if isinstance(a, dict)}
    missing = []
    for c in batch:
        item = by_id.get(c["id"])
        if not item:
            store.update_case(sid, c["id"], status="ANALYSIS_MISSING")
            missing.append(c["id"])
            continue
        item["problems"] = check(item, c["raw"], ctx["refs"], ctx["smap"].get("actions", []), generated=True,
                                 library=ctx.get("bd_library"))
        item["files"] = [name for name in (item.get("files") or []) if name in ctx["files"]]
        item.pop("answers", None)
        if item.get("conflicts"):
            item.setdefault("decisions", {})
        store.update_case(sid, c["id"], analysis=item, status="REVIEW")
        store.event(sid, "analyzed", c["id"], {"verdict": item.get("verdict"), "problems": item["problems"]})
    return missing


def pending(sid, only=None):
    return [c for c in store.cases(sid) if c["selected"] and (only is None or c["id"] in only)]


def import_answer(sid, answer, *, ids=None):
    """The coordinating session analysed the cases itself: store its JSON (same checks as an agent answer).
    Only the cases named in `ids` (default: the ids in the answer) are touched; the others keep their analysis."""
    ctx = _ctx(sid)
    if isinstance(answer, dict):
        answer = [answer]
    given = [a.get("id") for a in answer if isinstance(a, dict)]
    wanted = set(ids) if ids else set(given)
    selected = {c["id"]: c for c in pending(sid)}
    todo = [c for cid, c in selected.items() if cid in wanted]
    missing = apply_answer(sid, ctx, todo, answer)
    if selected and all(c["analysis"] or c["id"] in {x["id"] for x in todo} and c["id"] not in missing for c in selected.values()):
        store.set_phase(sid, "REVIEW")
        store.event(sid, "ready_for_review")
    dropped = {c["id"]: (store.case(sid, c["id"])["analysis"] or {}).get("dropped_questions") for c in todo if c["id"] not in missing}
    return {"stored": [c["id"] for c in todo if c["id"] not in missing], "missing": missing,
            "dropped_questions": {k: v for k, v in dropped.items() if v},
            "unknown_ids": [x for x in given if x not in selected],
            "without_analysis": [cid for cid in selected if cid not in wanted and not selected[cid]["analysis"]]}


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
            reasons.extend(f"{c['id']}: {problem}" for problem in a.get("problems", [])
                           if problem.endswith(_BD_QUOTE_MISSING))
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
