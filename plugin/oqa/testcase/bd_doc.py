"""The fixed shape of a parsed Basic Design page (`oqa.bd/1`), and the check that a draft has it.

A page describes one screen of the Odoo being tested: front matter, then six sections in a fixed order. Every row cites the cell it
comes from (`Ref`), and `oqa bd submit` checks that the cell exists, so a page can always be traced back to the workbook.
"""
import re

from .validate import Cells

FORMAT = "oqa.bd/1"
REQUIRED_META = ("format", "source", "sha256", "sheet", "screen")
OPTIONAL_META = ("model", "menu", "action")
# section -> its table columns, or None for a bullet list, or "text" for a paragraph
SECTIONS = {
    "Mục đích": "text",
    "Field": ("Field", "Nhãn", "Kiểu", "Bắt buộc", "Điều kiện", "Ghi chú", "Ref"),
    "Nút và thao tác": ("Nút", "Nhãn", "Điều kiện hiện", "Kết quả", "Ref"),
    "Trạng thái và luồng": ("Từ", "Đến", "Điều kiện", "Ref"),
    "Quy tắc nghiệp vụ": None,
    "Câu hỏi còn mở": None,
}
NONE_TEXT = {"không có", "không có.", "-", ""}
REF_AT_END = re.compile(r"\(Ref:\s*([^)]+)\)\s*$")
TECHNICAL = re.compile(r"[a-z_][a-z0-9_.]*\Z")


def split_front_matter(text):
    """({key: value}, body) of a page. Front matter is `key: value` lines between two `---` lines."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    if end is None:
        return {}, text
    meta = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.split(" #")[0].strip().strip('"')
    return meta, "\n".join(lines[end + 1:])


def sections(body):
    """{heading: [lines]} for the `## ` sections, in order of appearance, plus the `# ` title as key `#`."""
    found, current = {}, None
    for line in body.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            found[current] = []
        elif line.startswith("# ") and "#" not in found:
            found["#"] = [line[2:].strip()]
        elif current is not None:
            found[current].append(line)
    return found


def split_row(line):
    cells = re.split(r"(?<!\\)\|", line.strip())[1:-1]
    return [c.strip().replace("\\|", "|") for c in cells]


def table(lines):
    """(columns, rows) of the first markdown table in `lines`, or ([], [])."""
    rows = [split_row(line) for line in lines if line.strip().startswith("|")]
    if len(rows) < 2:
        return [], []
    return rows[0], [r for r in rows[2:]]


def bullets(lines):
    return [line.strip()[2:].strip() for line in lines if line.strip().startswith("- ")]


def refs_in(text):
    return [r.strip() for r in re.split(r"[;,]", text) if r.strip()]


def _check_refs(problems, where, text, cells):
    found = refs_in(text)
    if not found:
        problems.append(f"{where}: needs a Ref, the cell this row comes from (for example Sheet!B5)")
    for ref in found:
        content = cells.text(ref)
        if content is None:
            problems.append(f"{where}: Ref {ref!r} is not a cell or range of an existing sheet (write Sheet!B5 or Sheet!B5:D9)")
        elif not content:
            problems.append(f"{where}: Ref {ref!r} points at empty cells")


def problems(text, book, meta_expected=None) -> list[str]:
    """Everything wrong with a draft, against the workbook `book` (the cells of `oqa bd read`). Empty when it can be stored."""
    meta, body = split_front_matter(text)
    found = []
    found += [f"front matter: missing {key}" for key in REQUIRED_META if not meta.get(key)]
    if meta.get("format") and meta["format"] != FORMAT:
        found.append(f"front matter: format must be {FORMAT}")
    unknown = sorted(set(meta) - set(REQUIRED_META) - set(OPTIONAL_META))
    if unknown:
        found.append(f"front matter: unknown keys {unknown}")
    if meta.get("sha256") and meta["sha256"] != book["sha256"]:
        found.append("front matter: sha256 is not the one of the workbook that was read")
    if meta.get("sheet") and meta["sheet"] not in {s["name"] for s in book["sheets"]}:
        found.append(f"front matter: sheet {meta['sheet']!r} does not exist")
    found.extend(f"front matter: {k} must be {v!r}" for k, v in (meta_expected or {}).items() if meta.get(k) != v)
    parts = sections(body)
    if not (parts.get("#") or [""])[0]:
        found.append("missing the title line: `# <screen name>`")
    if sum(line.startswith("## ") for line in body.splitlines()) != len([h for h in parts if h != "#"]):
        found.append("duplicate section heading")
    order = [h for h in parts if h != "#"]
    if order != list(SECTIONS):
        found.append(f"sections must be, in this order: {', '.join(SECTIONS)}. Found: {', '.join(order) or 'none'}")
    if found and (not meta.get("sheet") or meta["sheet"] not in {s["name"] for s in book["sheets"]}):
        return found
    cells = Cells(book)
    for heading, shape in SECTIONS.items():
        lines = parts.get(heading)
        if lines is None:
            continue
        found += _check_section(heading, shape, lines, meta.get("sheet", ""), cells)
    return found


def _check_section(heading, shape, lines, sheet, cells):
    found = []
    content = [line for line in lines if line.strip()]
    if shape == "text":
        if not content or " ".join(content).strip().lower() in NONE_TEXT:
            found.append(f"{heading}: say in a sentence or two what the screen is for")
    elif isinstance(shape, tuple):
        columns, rows = table(lines)
        if not columns:
            if not content or " ".join(content).strip().lower() not in NONE_TEXT:
                found.append(f"{heading}: write the table `| {' | '.join(shape)} |` or the words `Không có.`")
            return found
        if tuple(columns) != shape:
            return [f"{heading}: columns must be {' | '.join(shape)}. Found: {' | '.join(columns)}"]
        if not rows or not all(line.strip().startswith("|") and line.strip().endswith("|") for line in content):
            found.append(f"{heading}: write complete table rows or Không có.")
        separator = split_row(content[1])
        if len(separator) != len(shape) or not all(re.fullmatch(r":?-+:?", cell) for cell in separator):
            found.append(f"{heading}: missing table separator")
        for number, row in enumerate(rows, 1):
            where = f"{heading} row {number}"
            if len(row) != len(shape):
                found.append(f"{where}: {len(row)} cells, expected {len(shape)}")
                continue
            if not row[1 if heading == "Field" else 0]:
                found.append(f"{where}: the {'Nhãn' if heading == 'Field' else shape[0]} cell is empty")
            if heading == "Field" and row[0] not in ("-", "") and not TECHNICAL.match(row[0]):
                found.append(f"{where}: Field is a technical name such as partner_id, or `-` when the design gives none. Not {row[0]!r}")
            _check_refs(found, where, row[-1], cells)
    else:
        items = bullets(lines)
        if not content or (len(items) != len(content) and " ".join(content).strip().lower() not in NONE_TEXT):
            found.append(f"{heading}: write bullet lines `- <text> (Ref: Sheet!B5)` or the words `Không có.`")
        for number, item in enumerate(items, 1):
            match = REF_AT_END.search(item)
            if not match:
                found.append(f"{heading} item {number}: end it with (Ref: Sheet!B5)")
            else:
                _check_refs(found, f"{heading} item {number}", match.group(1), cells)
    return found


def references(text):
    """All workbook references actually used in the reviewed page, in document order."""
    _, body = split_front_matter(text)
    parts = sections(body)
    refs = []
    for heading, shape in SECTIONS.items():
        lines = parts.get(heading, [])
        if isinstance(shape, tuple):
            for row in table(lines)[1]:
                refs.extend(refs_in(row[-1]))
        elif shape is None:
            for item in bullets(lines):
                refs.extend(refs_in(REF_AT_END.search(item).group(1)))
    return list(dict.fromkeys(refs))


def summary(text) -> dict:
    """What the index keeps about a page: its meta and the technical field names, for search."""
    meta, body = split_front_matter(text)
    parts = sections(body)
    _, rows = table(parts.get("Field", []))
    return {**{k: meta.get(k, "") for k in (*REQUIRED_META, *OPTIONAL_META)}, "title": (parts.get("#") or [""])[0],
            "fields": [r[0] for r in rows if r and r[0] not in ("-", "")], "labels": [r[1] for r in rows if len(r) > 1]}
