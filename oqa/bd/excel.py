"""Fast, dependency-free Excel (.xlsx/.xlsm) and text/docx reader for Basic Design (BD) workbooks."""
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_T_TAG = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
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


def read_xlsx_sheets(path, *, skip_hidden=True, skip_meta=True):
    """Return list of {name, kind, rows: list[list[str]]} from an .xlsx/.xlsm file using stdlib only."""
    p = Path(path)
    out = []
    with zipfile.ZipFile(p) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(_T_TAG)))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for rel in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                rels[rel.attrib["Id"]] = rel.attrib["Target"].lstrip("/")
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        for sh in wb.findall(".//m:sheet", NS):
            sname = sh.attrib["name"]
            if skip_hidden and sh.attrib.get("state") in ("hidden", "veryHidden"):
                continue
            kind = classify_sheet(sname)
            if skip_meta and kind == "meta":
                continue
            target = rels.get(sh.attrib.get(_R_ID, ""), "")
            if not target:
                continue
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in names:
                continue
            rows = []
            sroot = ET.fromstring(z.read(target))
            for row in sroot.findall(".//m:sheetData/m:row", NS):
                vals = []
                for c in row.findall("m:c", NS):
                    t = c.attrib.get("t")
                    v = c.find("m:v", NS)
                    if t == "s" and v is not None and v.text is not None:
                        idx = int(v.text)
                        val = shared[idx] if 0 <= idx < len(shared) else ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(_T_TAG))
                    elif v is not None and v.text is not None:
                        val = v.text
                    else:
                        val = ""
                    val = _norm_cell(val)
                    if val:
                        vals.append(val)
                if vals:
                    rows.append(vals)
            out.append({"name": sname, "kind": kind, "rows": rows})
    return out


def read_bd_file(path):
    """Unified reader for .xlsx/.xlsm/.md/.txt/.docx returning structured sheets."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return read_xlsx_sheets(p)
    if ext == ".docx":
        with zipfile.ZipFile(p) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        paras = [_norm_cell(re.sub(r"<[^>]+>", "", para)) for para in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)]
        return [{"name": p.stem, "kind": "overview", "rows": [[x] for x in paras if x]}]
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    rows = [[line.strip()] for line in text.splitlines() if line.strip()]
    return [{"name": p.stem, "kind": "overview", "rows": rows}]
