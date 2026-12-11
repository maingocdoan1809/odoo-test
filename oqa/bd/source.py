"""Keep Excel source context available after the compact BD is built."""
import re
from pathlib import Path

from .. import paths
from . import excel, manifest

EXCEL = {".xlsx", ".xlsm"}
SCHEMA = 1
_WORD = re.compile(r"[\w-]{2,}")
_LEGEND = re.compile(r"legend|revision|history|change log|lịch sử|chú giải|quy ước|凡例|改版|変更履歴", re.I)


def load_workbook(path, assets=None):
    sheets = excel.read_xlsx_sheets(path, skip_meta=False, skip_hidden=False, assets=assets)
    for sheet in sheets:
        if sheet["hidden"]:
            sheet["visuals"] = []
    return {"name": Path(path).name, "path": str(Path(path).resolve()), "sheets": sheets}


def _cell_values(sheet):
    for row in sheet["layout"]:
        yield " | ".join(cell["text"] for cell in row["cells"] if cell["text"])
        yield from (cell["note"] for cell in row["cells"] if cell["note"])
    yield from sheet["notes"].values()
    yield from (item["label"] for item in sheet["visuals"] if item.get("label"))


def active_text(document):
    """Quotable text excludes deletions, hidden sheets and revision logs."""
    return "\n".join(line for sheet in document["sheets"]
                     if not sheet["hidden"] and not _LEGEND.search(sheet["name"])
                     for line in _cell_values(sheet) if line)


def cache_path(ws, model):
    return manifest.knowledge_dir(ws) / "bd" / "sources" / f"{Path(model).name}.json"


def write_cache(ws, model, workbooks):
    target = cache_path(ws, model)
    if not workbooks:
        target.unlink(missing_ok=True)
        return
    # The compact writer uses rows too. Cache the layout only to avoid storing the same text twice.
    documents = [{"name": doc["name"], "path": doc["path"], "sheets": [{k: v for k, v in sheet.items() if k != "rows"}
                                                   for sheet in doc["sheets"]]} for doc in workbooks]
    paths.write_json(target, documents)


def all_cached(ws, models=None):
    folder = manifest.knowledge_dir(ws) / "bd" / "sources"
    files = sorted({cache_path(ws, m) for m in models if m}) if models else sorted(folder.glob("*.json"))
    seen = set()
    for path in files:
        for doc in paths.read_json(path, []) or []:
            # A workbook can be reused as a reference; distinguish documents with the same basename.
            key = doc.get("path", doc["name"])
            if key not in seen:
                seen.add(key)
                yield doc


def _row_text(row):
    cells = []
    for cell in row["cells"]:
        notes = []
        if cell["has_deletion"]:
            notes.append("crossed-out text omitted")
        for run in cell["formatting"]:
            attributes = ", ".join(f"{k}={v}" for k, v in run.items() if k != "text")
            notes.append(f"{run['text']!r} [{attributes}]")
        if cell["note"]:
            notes.append(f"Excel note: {cell['note']}")
        hints = f" ({'; '.join(notes)})" if notes else ""
        value = cell["text"].replace("\n", " ").replace("|", "\\|")
        cells.append(f"{cell['address']} {value}{hints}".rstrip())
    return " | ".join(cells)


def _visual_text(item):
    kinds = {"pic": "picture", "sp": "shape", "cxnSp": "connector", "graphicFrame": "chart or diagram"}
    detail = [str(item[k]) for k in ("name", "description", "label") if item.get(k)]
    if item.get("from") or item.get("to"):
        detail.append(f"{item.get('from', '?')} → {item.get('to', '?')}")
    if item.get("series"):
        detail.append(f"source ranges {', '.join(item['series'])}")
    if item.get("file"):
        detail.append(f"open image at {item['file']}")
    return f"- {kinds[item['kind']]} {item['area']}: " + " | ".join(detail)


def describe(document, query="", *, max_chars=7000):
    """Give the coordinator nearby rows, worksheet structure and paths to original visual evidence."""
    terms = set(_WORD.findall(query.casefold()))
    candidates = []
    for sheet in document["sheets"]:
        if sheet["hidden"]:
            continue
        rows = [_row_text(r) for r in sheet["layout"]]
        legend = bool(_LEGEND.search(sheet["name"]))
        matches = [(len(terms & set(_WORD.findall(line.casefold()))), i) for i, line in enumerate(rows)]
        best = sorted(matches, key=lambda pair: (-pair[0], pair[1]))
        selected = set(range(min(len(rows), 8 if legend else 3)))
        for score, i in best[:6]:
            if score:
                selected.update(range(max(0, i - 2), min(len(rows), i + 3)))
        if len(rows) <= 22:
            selected.update(range(len(rows)))
        heading = f"#### {document['name']} / {sheet['name']}"
        if legend:
            heading += " (editorial context)"
        metadata = [f"- Table {t['name']}: {t['area']}" for t in sheet["tables"]]
        if sheet["merges"]:
            metadata.append("- Merged cells: " + ", ".join(sheet["merges"][:20]))
        if sheet["conditional"]:
            metadata.append("- Conditional formatting present: " + ", ".join(sheet["conditional"][:20]))
        metadata += [_visual_text(item) for item in sheet["visuals"][:20]]
        metadata += [f"- Excel note at {address}: {note}" for address, note in sheet["notes"].items()]
        lines = [heading, *metadata, *(rows[i] for i in sorted(selected))]
        if len(selected) < len(rows):
            lines.append(f"(excerpt; check remaining rows in {document.get('path', document['name'])})")
        score = max((s for s, _ in matches), default=0) + len(terms & set(_WORD.findall(heading.casefold())))
        candidates.append((legend, score, lines))
    out, size = [], 0
    for _, _, lines in sorted(candidates, key=lambda item: (not item[0], -item[1])):
        for line in lines:
            if size + len(line) + 1 > max_chars:
                if out:
                    return "\n".join(out) + "\n(Excel context limited; inspect the relevant source range)"
                return ""
            out.append(line)
            size += len(line) + 1
        out.append("")
    return "\n".join(out).strip()


def context_for_case(ws, models, query, *, max_chars):
    chunks, remaining = [], max_chars
    for document in all_cached(ws, models):
        if remaining < 450:
            break
        text = describe(document, query, max_chars=min(remaining, 6000))
        if text:
            chunks.append(text)
            remaining -= len(text) + 2
    return "\n\n".join(chunks)


def usable_compact(manifest_data, model):
    """An existing Excel-derived Markdown cache needs one resync to exclude deleted text."""
    screen = (manifest_data.get("screens") or {}).get(model) or {}
    if screen.get("source_schema") == SCHEMA:
        return True
    files = manifest_data.get("bd_files") or {}
    return not any(Path(files.get(doc_id, {}).get("path", "")).suffix.lower() in EXCEL
                   for doc_id in screen.get("bd_ids", []))


def message_file(ws):
    manifest_data = manifest.load_manifest(ws)
    files = manifest_data.get("bd_files") or {}
    for doc_id, record in (manifest_data.get("shared") or {}).items():
        if (Path(files.get(doc_id, {}).get("path", "")).suffix.lower() in EXCEL
                and record.get("source_schema") != SCHEMA):
            return None
    path = manifest.knowledge_dir(ws) / "bd" / "shared" / "messages.md"
    return path if path.is_file() else None
