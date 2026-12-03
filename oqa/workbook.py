"""Read testcases from a workbook (one case per row, or a case over several rows with merged/empty ID cells) and find the header
by synonyms in English, Vietnamese and Japanese. Results are written to a copy, in the case's own row."""
import re
from pathlib import Path

from . import OqaError

SYNONYMS = {
    "id": ["id", "case id", "testcase id", "tc id", "số testcase", "mã testcase", "mã test case", "mã case", "mã", "no", "no.", "stt", "項番", "テストケースid", "ケースid", "番号"],
    "title": ["title", "name", "testcase", "test case", "summary", "tiêu đề", "tên", "tên testcase", "chức năng", "項目", "テスト項目", "タイトル", "概要"],
    "precondition": ["precondition", "pre-condition", "preconditions", "điều kiện", "tiền điều kiện", "điều kiện tiền đề", "điều kiện tiên quyết", "前提条件", "事前条件"],
    "steps": ["steps", "step", "procedure", "test steps", "các bước", "bước", "thao tác", "hành động", "bước thực hiện", "手順", "操作手順", "テスト手順"],
    "expected": ["expected", "expect", "expected result", "expected results", "kết quả mong đợi", "kết quả mong muốn", "kỳ vọng", "期待結果", "期待値", "確認内容"],
    "role": ["role", "profile", "user", "account", "vai trò", "tài khoản", "ロール", "ユーザー", "権限"],
    "data": ["data", "test data", "dữ liệu", "dữ liệu test", "テストデータ", "入力値"],
    "result": ["result (oqa)", "test result", "result", "kết quả kiểm thử", "kết quả", "テスト結果", "結果"],
}
RESULT_HEADERS = ["Result (oqa)", "Note (oqa)", "Evidence (oqa)", "RPC setup (oqa)", "Tested at (oqa)"]


def _norm(v):
    return re.sub(r"\s+", " ", str(v or "")).strip().lower().rstrip(":")


def _find_header(ws, max_rows=15):
    best = (0, None, None)
    for r in range(1, min(ws.max_row, max_rows) + 1):
        cols = {}
        priority = {}
        for c in range(1, min(ws.max_column, 60) + 1):
            v = _norm(ws.cell(r, c).value)
            for key, words in SYNONYMS.items():
                if v in words and (key not in cols or words.index(v) < priority[key]):
                    cols[key] = c
                    priority[key] = words.index(v)
        score = len(cols) + (2 if "steps" in cols else 0) + (2 if "expected" in cols else 0)
        if score > best[0]:
            best = (score, r, cols)
    _, row, cols = best
    # a table needs several recognized headers on one row; a lone "Steps" label in a key/value sheet is not a table
    if not cols or len(cols) < 3 or ("steps" not in cols and "expected" not in cols):
        return None, None
    return row, cols


def _merged_value(ws, r, c, merged):
    v = ws.cell(r, c).value
    if v is None:
        for rng in merged:
            if rng.min_row <= r <= rng.max_row and rng.min_col <= c <= rng.max_col:
                return ws.cell(rng.min_row, rng.min_col).value
    return v


def read(path, selection=None, sheets=None):
    """[{id, sheet, row, rows, title, precondition, steps, expected, role, data}]"""
    import openpyxl
    path = Path(path)
    if not path.is_file():
        raise OqaError(f"Workbook not found: {path}")
    wb = openpyxl.load_workbook(path, data_only=True)
    regions = _regions(selection)
    out = []
    for ws in wb.worksheets:
        if sheets and ws.title not in sheets:
            continue
        if regions and not any(s == ws.title for s, _ in regions if s):
            if all(s for s, _ in regions):
                continue
        hrow, cols = _find_header(ws)
        if not hrow:
            continue
        merged = list(ws.merged_cells.ranges)
        current = None
        for r in range(hrow + 1, ws.max_row + 1):
            get = {k: _merged_value(ws, r, c, merged) for k, c in cols.items() if k != "result"}
            if not any(str(v or "").strip() for v in get.values()):
                continue
            cid = str(get.get("id") or "").strip()
            if current and (not cid or cid == current["id"]):
                for k in ("steps", "expected", "precondition", "data"):
                    v = str(get.get(k) or "").strip()
                    if v and v not in current[k]:
                        current[k] = (current[k] + "\n" + v).strip()
                current["rows"].append(r)
                continue
            if not cid:
                cid = f"R{r}"
            current = {"id": cid, "sheet": ws.title, "row": r, "rows": [r], **{k: str(get.get(k) or "").strip() for k in
                       ("title", "precondition", "steps", "expected", "role", "data")}}
            if "result" in cols:
                current["result_cell"] = f"{ws.title}!{ws.cell(r, cols['result']).coordinate}"
            out.append(current)
    multi = len({c["sheet"] for c in out}) > 1
    for c in out:
        c["key"] = f"{c['sheet']}!{c['id']}" if multi else c["id"]
    if selection:
        out = [c for c in out if _selected(c, selection, regions)]
    if not out:
        raise OqaError(f"No testcase found in {path.name}" + (f" for {selection!r}" if selection else "") +
                       ": the header needs a Steps or Expected column (English, Vietnamese or Japanese names).")
    seen = set()
    for c in out:
        if c["key"] in seen:
            c["key"] = f"{c['key']}@{c['row']}"
        seen.add(c["key"])
        c["id"] = c["key"]
    return out


def _regions(selection):  # noqa: C901
    """'Sheet!A5:R5,Other!A7:R9' -> [(sheet, (row_from, row_to))]"""
    out = []
    for part in (selection or "").split(","):
        if "!" not in part and ":" not in part:          # "AL01" is a case id, not cell AL1
            continue
        m = re.fullmatch(r"\s*(?:'?(.+?)'?!)?[A-Z]+(\d+)(?::[A-Z]+(\d+))?\s*", part)
        if m:
            out.append((m.group(1), (int(m.group(2)), int(m.group(3) or m.group(2)))))
    return out


def _selected(case, selection, regions):
    if regions:
        return any((not s or s == case["sheet"]) and any(a <= r <= b for r in case["rows"]) for s, (a, b) in regions)
    wanted = {w.strip() for w in selection.split(",") if w.strip()}
    return case["id"] in wanted or case["key"] in wanted or case["id"].split("!")[-1] in wanted


def write_results(src, dst, results):
    """results: {case_key: {sheet, row, verdict, note, evidence, rpc, at}} -> copy of the workbook with oqa columns filled in each case row."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.load_workbook(src)
    fills = {"PASS": "C6EFCE", "FAIL": "FFC7CE", "BLOCKED": "FFEB9C", "ERROR": "FFEB9C", "SKIPPED": "D9D9D9"}
    by_sheet = {}
    for key, r in results.items():
        by_sheet.setdefault(r["sheet"], []).append(r)
    for sheet, rows in by_sheet.items():
        if sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        hrow, _ = _find_header(ws)
        hrow = hrow or 1
        col = {}
        for c in range(1, ws.max_column + 1):
            v = str(ws.cell(hrow, c).value or "")
            if v in RESULT_HEADERS:
                col[v] = c
        nxt = ws.max_column + 1
        for h in RESULT_HEADERS:
            if h not in col:
                col[h] = nxt
                ws.cell(hrow, nxt, h).font = Font(bold=True)
                nxt += 1
        for r in rows:
            if r.get("result_cell"):                        # layout mapped by the agent (e.g. one sheet per case)
                rs, _, cell = r["result_cell"].rpartition("!")
                wb[rs.strip("'") or sheet][cell] = r.get("verdict", "")
                continue
            if not r.get("row"):
                continue
            vals = [r.get("verdict", ""), r.get("note", ""), r.get("evidence", ""), r.get("rpc", ""), r.get("at", "")]
            for h, v in zip(RESULT_HEADERS, vals):
                ws.cell(r["row"], col[h], v)
            if r.get("verdict") in fills:
                ws.cell(r["row"], col[RESULT_HEADERS[0]]).fill = PatternFill("solid", fgColor=fills[r["verdict"]])
    return wb


#
# Header synonyms cover the common "one case per row" table. Real workbooks also have one sheet per case, key/value blocks,
# steps in several rows, headers on two rows, other languages. Then the agent reads a dump of the cells and answers WHERE each
# part of each case is (cell ranges). The text itself is always copied from the cells by code, word for word, so the
# testcase quotes used as the basis of a verdict stay exact.

LAYOUT_PROMPT = """You map the layout of a testcase workbook. Below is a dump of its non-empty cells as `Sheet!A1: text`.
Find every testcase and answer with ONE JSON array, one object per testcase:
{"id": "the case id as written (or a short id you make from sheet and row)",
 "sheet": "sheet name",
 "title": ["Sheet!B5"], "precondition": [], "steps": ["Sheet!D5:D9"], "expected": ["Sheet!E5:E9"], "role": [], "data": [],
 "result_cell": "Sheet!H5 or null: where a PASS/FAIL would be written (an empty result/status cell of this case), null if none"}
Each field is a list of cells or ranges whose text belongs to that part. Use [] when the part is absent. Do not copy the text itself.
Skip sheets that are not testcases (cover, history, legend, evidence).
"""


def dump(path, max_cells=6000, max_len=300):
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    lines = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None and str(cell.value).strip():
                    lines.append(f"{ws.title}!{cell.coordinate}: {str(cell.value).strip()[:max_len]}")
                    if len(lines) >= max_cells:
                        return "\n".join(lines) + "\n(cut)"
    return "\n".join(lines)


def _cells(wb, ref):
    from openpyxl.utils.cell import range_boundaries
    sheet, _, rng = ref.rpartition("!")
    ws = wb[sheet.strip("'")]
    c1, r1, c2, r2 = range_boundaries(rng if ":" in rng else f"{rng}:{rng}")
    out = []
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            v = ws.cell(r, c).value
            if v is not None and str(v).strip():
                out.append((r, str(v).strip()))
    return out


def read_by_layout(path, layout):
    """Cases from the agent's layout map. Text comes from the cells, never from the agent."""
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    out = []
    for item in layout:
        case = {"id": str(item.get("id") or "").strip(), "sheet": item.get("sheet", ""), "rows": [], "result_cell": item.get("result_cell")}
        for part in ("title", "precondition", "steps", "expected", "role", "data"):
            texts = []
            for ref in item.get(part) or []:
                try:
                    cells = _cells(wb, ref)
                except (KeyError, ValueError):
                    continue
                texts += [t for _, t in cells]
                case["rows"] += [r for r, _ in cells]
            case[part] = "\n".join(dict.fromkeys(texts))
        if not case["steps"] and not case["expected"]:
            continue
        case["rows"] = sorted(set(case["rows"])) or [0]
        case["row"] = case["rows"][0]
        case["id"] = case["id"] or f"{case['sheet']}-R{case['row']}"
        case["key"] = case["id"]
        out.append(case)
    seen = set()
    for c in out:
        if c["key"] in seen:
            c["key"] = c["id"] = f"{c['sheet']}!{c['id']}"
        seen.add(c["key"])
    return out


def read_any(path, selection=None, ask=None, log_dir=None):
    """Header table when it is clearly one; otherwise (or when it finds nothing) the agent maps the layout."""
    try:
        cases = read(path, selection)
        if cases and all(c["steps"] or c["expected"] for c in cases):
            return cases, "header"
    except OqaError:
        cases = []
    if ask is None:
        raise OqaError(f"{Path(path).name}: no header table found and no agent to map the layout.")
    from .agents import host
    layout = host.extract_json(ask("analyze", LAYOUT_PROMPT + "\n\n" + dump(path), log_dir=log_dir))
    cases = read_by_layout(path, layout if isinstance(layout, list) else [layout])
    if selection:
        regions = _regions(selection)
        cases = [c for c in cases if _selected(c, selection, regions)]
    if not cases:
        raise OqaError(f"{Path(path).name}: the agent found no testcase" + (f" for {selection!r}." if selection else "."))
    return cases, "agent"
