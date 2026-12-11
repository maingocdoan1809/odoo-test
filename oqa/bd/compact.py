"""Synthesize compact, Sitemap-first, topic-sliced Markdown files from Basic Design (BD) workbooks."""
import re
from pathlib import Path

from .. import OqaError, paths, workspace
from ..odoo import sitemap
from . import excel, manifest as bd_manifest, source

_HEADER_NOISE = re.compile(r"^(?:文書名|システム名|プロジェクト名|D040\d{2}_|No$|\d+$|ver\d)", re.I)
_MSG_ID_RE = re.compile(r"\b(?:COM|ERR|WRN|INF|MSG)_\d{2,5}\b")
_SHARED_REF_RE = re.compile(r"[「\[]([^「」\[\]]+\.xlsx?)[」\]]")


def _clean_rows(rows):
    """Drop repeated Japanese BD page headers (文書名 / D04012_... / column header rows)."""
    out = []
    for r in rows:
        if not r:
            continue
        first = r[0]
        if first.startswith("文書名") or first.startswith("D040") or (len(r) >= 4 and r[0] == "No" and "Item Name" in " ".join(r)):
            continue
        out.append(r)
    return out


def _extract_overview(sheets, role):
    bullets = []
    for sh in sheets:
        if sh["kind"] != "overview":
            continue
        for r in _clean_rows(sh["rows"]):
            line = " ".join(r)
            if any(k in line for k in ("1 概要", "1.1", "1.2", "Mục đích", "User sử dụng")):
                continue
            if len(line) >= 6:
                bullets.append(line[:220])
    return [f"[{role}] {b}" for b in dict.fromkeys(bullets)][:5]


def _extract_dynamic_rules(sheets, role):
    """Extract only high-signal dynamic rules from Item Definition (skip static boilerplate already in Sitemap)."""
    rules = []
    variants = []
    popups = []
    shared_refs = set()
    for sh in sheets:
        if sh["kind"] != "items":
            continue
        for r in _clean_rows(sh["rows"]):
            line = " | ".join(r)
            for m in _SHARED_REF_RE.findall(line):
                shared_refs.add(m)
            if re.search(r"Pop-up\s+[^\s|]+", line, re.I) and line.startswith("4."):
                popups.append(line[:140])
            m_rt = re.search(r"(?:レコードタイプ|Record\s*Type)[^\n|]{0,40}(\d{2}_[^\s|\"」]+)", line, re.I)
            if m_rt:
                variants.append(m_rt.group(1))
            # High-signal dynamic conditions: domain filters, conditional required/readonly/invisible, tooltips, onchange
            if any(k in line for k in ("条件：", "条件:", "ID in ", "điều kiện", "phụ thuộc", "tooltip", "ツールチップ",
                                       "trường hợp", "khi chọn", "khi thay đổi", "Refer", "refer", "ẩn khi", "readonly",
                                       "disable", "bắt buộc khi", "hiển thị khi")):
                # Deduplicate boilerplate record-type note
                if "Đây là giá trị được refer sau khi chọn Record type" in line:
                    continue
                compact = re.sub(r"\s*\|?\s*[-－]+\s*", " | ", line).strip(" |")
                if len(compact) >= 12:
                    rules.append(f"[{role}] {compact[:240]}")
    return list(dict.fromkeys(rules))[:35], sorted(set(variants)), list(dict.fromkeys(popups))[:20], sorted(shared_refs)


def _extract_check_specs(sheets, role):
    checks = []
    msg_ids = set()
    for sh in sheets:
        if sh["kind"] != "check_spec":
            continue
        for r in _clean_rows(sh["rows"]):
            line = " | ".join(r)
            if line.startswith("8 ") or line.startswith("8.") or "Danh sách event" in line or "Event List" in line:
                continue
            for mid in _MSG_ID_RE.findall(line):
                msg_ids.add(mid)
            if any(k in line for k in ("●", "必須", "lỗi", "error", "check", "COM_", "ERR_", "WRN_", "MSG_")) and len(line) >= 10:
                checks.append(f"[{role}] {line[:240]}")
    return list(dict.fromkeys(checks))[:35], sorted(msg_ids)


def _extract_topic_lines(sheets, kinds, limit=30):
    lines = []
    for sh in sheets:
        if sh["kind"] not in kinds:
            continue
        prefix = sh["name"]
        for r in _clean_rows(sh["rows"]):
            line = " | ".join(r)
            if len(line) < 10 or line.startswith(("5 処理内容", "5.1 処理内容")):
                continue
            # Keep headings, triggers, conditions, actions, formulas
            if (re.match(r"^\d+(?:\.\d+)*[)）]?\s", line)
                    or any(k in line for k in ("Click", "button", "Trường hợp", "Điều kiện", "tính", "gửi mail",
                                               "cập nhật", "tạo mới", "Popup", "Pop-up", "Import", "status", "ステータス"))):
                lines.append(f"[{prefix}] {line[:240]}")
    return list(dict.fromkeys(lines))[:limit]


def build_screen_md(model, bd_entries, *, actions=None, views=None, sitemap_hash="", constraints=None,
                    profile_diff=None, conflicts=None, workbooks=None):
    """Merge List + New + Detail + Panel BD files of ONE model/action into a compact, topic-sliced Markdown doc."""
    overview, dyn_rules, variants, popups, shared_refs = [], [], set(), [], set()
    checks, msg_ids = [], set()
    mail_lines, logic_lines, popup_lines, import_lines = [], [], [], []
    bd_sources = []

    for entry in bd_entries:
        role = entry.get("role") or "screen"
        sheets = (workbooks or {}).get(entry["path"])
        if sheets is None:
            sheets = excel.read_bd_file(entry["path"])
        bd_sources.append({
            "id": entry["id"], "role": role, "file": entry.get("name") or Path(entry["path"]).name,
            "sha256": entry["sha256"],
        })
        overview.extend(_extract_overview(sheets, role))
        dr, vt, pp, srefs = _extract_dynamic_rules(sheets, role)
        dyn_rules.extend(dr)
        variants.update(vt)
        popups.extend(pp)
        shared_refs.update(srefs)
        ck, mids = _extract_check_specs(sheets, role)
        checks.extend(ck)
        msg_ids.update(mids)
        if role == "panel" or "mail" in entry["id"].lower():
            mail_lines.extend(_extract_topic_lines(sheets, {"main_logic", "check_spec"}, limit=25))
        else:
            logic_lines.extend(_extract_topic_lines(sheets, {"domain_logic", "main_logic"}, limit=25))
            popup_lines.extend(_extract_topic_lines(sheets, {"popup_logic"}, limit=20))
            import_lines.extend(_extract_topic_lines(sheets, {"import_logic"}, limit=15))

    topics = []
    if mail_lines:
        topics.append("Mail")
    if logic_lines:
        topics.append("Logic & SLA")
    if popup_lines or popups:
        topics.append("Pop-ups")
    if import_lines:
        topics.append("Import")

    lines = [
        "---",
        f"model: {model}",
        f"actions: [{', '.join(actions or [])}]",
        f"views: [{', '.join(views or ['list', 'form'])}]",
        f"sitemap_hash: {sitemap_hash}",
        "bd_sources:",
        *[f"  - {{id: {s['id']}, role: {s['role']}, file: {s['file']}, sha256: {s['sha256']}}}" for s in bd_sources],
        f"shared_refs: [{', '.join(sorted(shared_refs))}]",
        f"message_ids: [{', '.join(sorted(msg_ids))}]",
        f"topics: [{', '.join(topics)}]",
        "status: fresh",
        "---",
        "",
        "## 1. Phạm vi & Chế độ màn hình",
        *(f"- {x}" for x in (list(dict.fromkeys(overview))[:8] or ["(Chưa có mô tả tổng quan trong BD)"])),
        "",
        "## 2. Quy tắc động & Phụ thuộc field (Sitemap-first Delta)",
    ]
    if variants:
        lines.append(f"- Biến thể / Record Type ({len(variants)}): {', '.join(sorted(variants))}")
    if profile_diff:
        for fn, states in sorted(profile_diff.items())[:15]:
            lines.append(f"- [Profile diff] `{fn}`: " + ", ".join(f"{k}={v}" for k, v in states.items()))
    lines.extend(f"- {x}" for x in (list(dict.fromkeys(dyn_rules))[:30] or ["(Không phát hiện quy tắc động bổ sung ngoài Sitemap)"]))

    lines += ["", "## 3. Ràng buộc dữ liệu & Check Spec (Validation)"]
    if constraints:
        for sc in (constraints.get("sql") or [])[:15]:
            lines.append(f"- [SQL] `{sc['name']}`: {sc['rule']} -> {sc['message']}")
        for pc in (constraints.get("python") or [])[:15]:
            flds = ", ".join(pc.get("fields") or [])
            msg = "; ".join(pc.get("messages") or [])
            lines.append(f"- [Code @constrains({flds})] `{pc['method']}`" + (f" -> {msg}" if msg else ""))
    lines.extend(f"- {x}" for x in (list(dict.fromkeys(checks))[:30] or ["(Chưa có bảng Check Spec trong BD)"]))

    lines += ["", "## 4. Xung đột BD vs Sitemap & Lưu ý Evidence"]
    lines.extend(f"- {c}" for c in (conflicts or ["(Chưa ghi nhận xung đột BD vs Sitemap)"]))

    if mail_lines:
        lines += ["", "## [Topic: Mail]", *(f"- {x}" for x in list(dict.fromkeys(mail_lines))[:25])]
    if logic_lines:
        lines += ["", "## [Topic: Logic & SLA]", *(f"- {x}" for x in list(dict.fromkeys(logic_lines))[:25])]
    if popup_lines or popups:
        lines += ["", "## [Topic: Pop-ups]",
                  *(f"- {x}" for x in list(dict.fromkeys(popups + popup_lines))[:20])]
    if import_lines:
        lines += ["", "## [Topic: Import]", *(f"- {x}" for x in list(dict.fromkeys(import_lines))[:15])]

    return "\n".join(lines) + "\n", topics


def build_shared_messages_md(path):
    """Extract Message ID -> text table from BD Message List workbook into compact markdown."""
    sheets = excel.read_bd_file(path)
    entries = []
    for sh in sheets:
        for r in _clean_rows(sh["rows"]):
            line = " | ".join(r)
            m = _MSG_ID_RE.search(line)
            if m:
                entries.append(f"- `{m.group(0)}`: {line[:240]}")
    header = [f"# Shared Messages ({Path(path).name})", ""]
    return "\n".join(header + list(dict.fromkeys(entries))) + "\n"


def sync(ws, *, model_map=None, profile="admin", force=False):
    """Incrementally sync workspace BD files into knowledge/bd/screens/<model>.md using hashBD tracking."""
    ws_data = workspace.load(ws)
    st = bd_manifest.status(ws, profile=profile)
    manifest = bd_manifest.load_manifest(ws)
    live_bd = st["bd_files"]
    smap = sitemap.load(ws, profile) or {}
    smap_hash = st["sitemap_hash"]
    constraints_all = sitemap.code_constraints(ws_data.get("source_dir")) if ws_data.get("source_dir") else {}

    # Shared messages doc
    shared_dir = bd_manifest.knowledge_dir(ws) / "bd" / "shared"
    for doc_id, info in live_bd.items():
        if info["role"] == "shared_messages":
            previous = (manifest.get("shared") or {}).get(doc_id, {})
            out_file = shared_dir / "messages.md"
            if (force or previous.get("sha256") != info["sha256"] or not out_file.is_file()
                    or previous.get("source_schema") != source.SCHEMA):
                paths.write_text(out_file, build_shared_messages_md(info["path"]))
                manifest.setdefault("shared", {})[doc_id] = {"file": "knowledge/bd/shared/messages.md", "sha256": info["sha256"], "source_schema": source.SCHEMA}

    # Group screen BD entries by model (from explicit model_map or existing manifest or doc_id fallback)
    by_model = {}
    existing_model_of = {}
    for model, sinfo in (manifest.get("screens") or {}).items():
        for did in sinfo.get("bd_ids") or []:
            existing_model_of[did] = model
    for doc_id, info in live_bd.items():
        if info["role"].startswith("shared_") or info["role"] == "batch":
            continue
        model = (model_map or {}).get(doc_id) or existing_model_of.get(doc_id) or doc_id
        if model in (".", "..") or not re.fullmatch(r"[\w.-]+", model):
            raise OqaError(f"Invalid BD model name: {model!r}")
        by_model.setdefault(model, []).append(info)

    updated, skipped = [], []
    knowledge_dir = bd_manifest.knowledge_dir(ws)
    screens_dir = knowledge_dir / "bd" / "screens"
    for model, entries in sorted(by_model.items()):
        new_hashes = {e["id"]: e["sha256"] for e in entries}
        prev = (manifest.get("screens") or {}).get(model) or {}
        rel_file = f"knowledge/bd/screens/{model}.md"
        abs_file = paths.ws_dir(ws) / rel_file
        excel_entries = [e["path"] for e in entries if Path(e["path"]).suffix.lower() in source.EXCEL]
        if (not force and abs_file.is_file()
                and prev.get("source_schema") == source.SCHEMA
                and (not excel_entries or source.cache_path(ws, model).is_file())
                and prev.get("bd_hashes") == new_hashes
                and (not smap_hash or prev.get("sitemap_hash") == smap_hash)):
            skipped.append(model)
            continue
        acts = [a["xmlid"] for a in smap.get("actions", []) if a.get("model") == model]
        documents = {p: source.load_workbook(p, knowledge_dir / "bd" / "media") for p in excel_entries}
        active_sheets = {p: [s for s in doc["sheets"] if not s["hidden"] and s["kind"] != "meta"]
                         for p, doc in documents.items()}
        md, topics = build_screen_md(
            model, entries, actions=acts, sitemap_hash=smap_hash,
            constraints=constraints_all.get(model),
            profile_diff=sitemap.profile_matrix(ws, model), workbooks=active_sheets,
        )
        if documents:
            marker = "\n## [Topic:"
            title = f"\n## Excel source context\n- Full cell, formatting and visual context: ../sources/{model}.json\n"
            start, found, rest = md.partition(marker)
            md = start + title + found + rest
        source.write_cache(ws, model, documents.values())
        paths.write_text(abs_file, md)
        manifest.setdefault("screens", {})[model] = {
            "file": rel_file,
            "actions": acts,
            "bd_ids": sorted(new_hashes),
            "bd_hashes": new_hashes,
            "sitemap_hash": smap_hash,
            "topics": topics,
            "status": "fresh",
            "source_schema": source.SCHEMA,
        }
        updated.append(model)


    for model in set(manifest.get("screens", {})) - set(by_model):
        if model not in (".", "..") and re.fullmatch(r"[\w.-]+", model):
            (screens_dir / f"{model}.md").unlink(missing_ok=True)
            source.write_cache(ws, model, [])
        del manifest["screens"][model]

    manifest["bd_files"] = live_bd
    if smap_hash:
        manifest.setdefault("sitemap_hashes", {})[profile] = smap_hash
    bd_manifest.save_manifest(ws, manifest)
    return {"updated": updated, "skipped": skipped, "bd_count": len(live_bd), "sitemap_hash": smap_hash}
