"""Fast, dependency-free Excel (.xlsx/.xlsm) and text/docx reader for Basic Design (BD) workbooks."""
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from .drawings import relationships, sheet_extras

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def classify_sheet(name: str) -> str:
    low = name.lower().strip()
    if any(k in low for k in ("表紙", "改版履歴", "history", "目次", "index", "画面一覧", "全体遷移", "レイアウト", "layout")):
        return "meta"
    if any(k in low for k in ("概要", "overview")):
        return "overview"
    if any(k in low for k in ("項目定義", "item definition", "screen item")):
        return "items"
    if any(k in low for k in ("チェック", "check spec", "validation")):
        return "check_spec"
    if any(k in low for k in ("アクセステーブル", "access table")):
        return "access_tables"
    if any(k in low for k in ("pop-up", "ポップアップ", "popup")):
        return "popup_logic"
    if any(k in low for k in ("import",)):
        return "import_logic"
    if any(k in low for k in ("ticket logic", "survey", "flow", "logic")):
        return "domain_logic"
    if any(k in low for k in ("処理内容", "process", "behavior")):
        return "main_logic"
    if any(k in low for k in ("編集要領", "edit table")):
        return "edit_table"
    if any(k in low for k in ("message", "メッセージ")):
        return "messages"
    return "other"


def _norm_cell(text: str) -> str:
    return " ".join((text or "").split())


def _color(element):
    return ",".join(f"{name}={value}" for name, value in element.attrib.items()) if element is not None else ""


def _font(node):
    if node is None:
        return {}
    result = {}
    for tag, field in (("strike", "strike"), ("b", "bold"), ("i", "italic"), ("u", "underline")):
        prop = node.find("m:" + tag, NS)
        if prop is not None:
            result[field] = prop.get("val", "1").lower() not in {"0", "false", "off", "none"}
    color = _color(node.find("m:color", NS))
    if color:
        result["color"] = color
    return result


def _styles(book):
    if "xl/styles.xml" not in book.namelist():
        return [{}]
    root = ET.fromstring(book.read("xl/styles.xml"))
    fonts = [_font(node) for node in root.findall("m:fonts/m:font", NS)]
    fills = [_color(node.find("m:patternFill/m:fgColor", NS)) for node in root.findall("m:fills/m:fill", NS)]
    styles = []
    for xf in root.findall("m:cellXfs/m:xf", NS):
        font_id, fill_id = int(xf.get("fontId", "0")), int(xf.get("fillId", "0"))
        style = dict(fonts[font_id]) if font_id < len(fonts) else {}
        if fill_id < len(fills) and fills[fill_id]:
            style["fill"] = fills[fill_id]
        styles.append(style)
    return styles


def _runs(node):
    if node is None:
        return []
    runs = [(run.findtext("m:t", "", NS), _font(run.find("m:rPr", NS))) for run in node.findall("m:r", NS)]
    return runs or [(node.findtext("m:t", "", NS), {})]


def _cell(cell, shared, styles, inherited_style):
    style_id = int(cell.get("s", inherited_style))
    style = styles[style_id] if style_id < len(styles) else {}
    typ, value = cell.get("t"), cell.findtext("m:v", "", NS)
    if typ == "s":
        index = int(value) if value else -1
        runs = shared[index] if 0 <= index < len(shared) else []
    elif typ == "inlineStr":
        runs = _runs(cell.find("m:is", NS))
    else:
        runs = [(value, {})]
    active, marked = [], []
    deleted = False
    for value, direct_style in runs:
        formatting = {**style, **direct_style}
        if formatting.pop("strike", False):
            deleted |= bool(value.strip())
            continue
        active.append(value)
        meaningful = {k: v for k, v in formatting.items() if v and v not in ("theme=1", "indexed=64", "auto=1")}
        if meaningful and value.strip():
            marked.append({"text": _norm_cell(value), **meaningful})
    return _norm_cell("".join(active)), marked, deleted


def read_xlsx_sheets(path, *, skip_hidden=True, skip_meta=True, assets=None):
    """Read visible BD values and preserve cell layout, formatting and drawings for source context."""
    with zipfile.ZipFile(path) as book:
        parts = set(book.namelist())
        shared = [_runs(node) for node in ET.fromstring(book.read("xl/sharedStrings.xml")).findall("m:si", NS)] \
            if "xl/sharedStrings.xml" in parts else []
        styles = _styles(book)
        rels = relationships(book, "xl/workbook.xml")
        sheets = []
        for sh in ET.fromstring(book.read("xl/workbook.xml")).findall(".//m:sheet", NS):
            name = sh.get("name")
            hidden = sh.get("state") in ("hidden", "veryHidden")
            kind = classify_sheet(name)
            if (skip_hidden and hidden) or (skip_meta and kind == "meta"):
                continue
            _, target = rels.get(sh.get(_R_ID), ("", ""))
            if target not in parts:
                continue
            root = ET.fromstring(book.read(target))
            notes, visuals = sheet_extras(book, target, assets)
            merges = [item.get("ref") for item in root.findall("m:mergeCells/m:mergeCell", NS)]
            tables = []
            for rel_kind, table in relationships(book, target).values():
                if rel_kind == "table" and table in parts:
                    entry = ET.fromstring(book.read(table))
                    tables.append({"name": entry.get("displayName"), "area": entry.get("ref")})
            columns = [(int(col.get("min")), int(col.get("max")), col.get("style"))
                       for col in root.findall("m:cols/m:col", NS) if col.get("style") is not None]
            rows, layout = [], []
            for row in root.findall("m:sheetData/m:row", NS):
                cells, values = [], []
                for number, cell in enumerate(row.findall("m:c", NS), 1):
                    address = cell.get("r", "")
                    column = 0
                    for char in address.rstrip("0123456789"):
                        column = column * 26 + ord(char) - 64
                    inherited = row.get("s") or next((s for lo, hi, s in columns if lo <= (column or number) <= hi), "0")
                    value, formatting, deleted = _cell(cell, shared, styles, inherited)
                    if value:
                        values.append(value)
                    if value or deleted or address in notes:
                        cells.append({"address": address, "text": value, "formatting": formatting,
                                      "has_deletion": deleted, "note": notes.pop(address, "")})
                if values:
                    rows.append(values)
                if cells:
                    layout.append({"row": row.get("r", ""), "cells": cells})
            sheets.append({"name": name, "kind": kind, "rows": rows, "layout": layout, "hidden": hidden,
                           "merges": merges, "tables": tables, "notes": notes, "visuals": visuals,
                           "conditional": [item.get("sqref", "") for item in root.findall("m:conditionalFormatting", NS)]})
        return sheets


def read_bd_file(path, *, assets=None):
    """Unified reader for .xlsx/.xlsm/.md/.txt/.docx returning structured sheets."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return read_xlsx_sheets(p, assets=assets)
    if ext == ".docx":
        with zipfile.ZipFile(p) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        paras = [_norm_cell(re.sub(r"<[^>]+>", "", para)) for para in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)]
        return [{"name": p.stem, "kind": "overview", "rows": [[x] for x in paras if x]}]
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    rows = [[line.strip()] for line in text.splitlines() if line.strip()]
    return [{"name": p.stem, "kind": "overview", "rows": rows}]
