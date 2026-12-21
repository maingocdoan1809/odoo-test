"""Capture a file delivered by a click in the current browser page."""
import hashlib
import html
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp

from .errors import ToolError


@dataclass(frozen=True)
class DownloadedFile:
    filename: str
    path: Path
    size: int


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def read_table(path):
    """Rows of a downloaded .xlsx or .csv as lists of text (first row = header). Other formats cannot be read."""
    path = Path(path)
    suffix = path.name.casefold().rpartition(".")[2]
    if suffix == "xlsx":
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            return [[_cell(c) for c in row] for row in book.worksheets[0].iter_rows(values_only=True)
                    if any(c is not None and str(c).strip() for c in row)]
        finally:
            book.close()
    if suffix == "csv":
        import csv
        with open(path, encoding="utf-8-sig", newline="") as fh:
            return [[_cell(c) for c in row] for row in csv.reader(fh) if any(c.strip() for c in row)]
    raise ToolError(f"Cannot read the content of a .{suffix} download: only .xlsx and .csv.")


def check_table(path, *, header=None, rows=None, contains=None):
    """(wanted, actual) when the file's content differs from what the testcase expects, else None. rows: the body exactly,
    in any order; contains: these rows are present; header: the first row."""
    table = read_table(path)
    head, body = (table[0] if table else []), table[1:]
    norm = lambda r: [_cell(c) for c in r]
    if header is not None and head != norm(header):
        return {"header": norm(header)}, {"header": head}
    if rows is not None and sorted(map(norm, rows)) != sorted(body):
        return {"rows": [norm(r) for r in rows]}, {"rows": body}
    missing = [norm(r) for r in (contains or []) if norm(r) not in body]
    return ({"contains": missing}, {"rows": body}) if missing else None


def capture_download(o, target, caption):
    from playwright.sync_api import Error as BrowserError

    o.shot(caption, [target])
    try:
        with o.page.expect_download(timeout=10000) as event:
            o._click_target(target)
        download = event.value
        filename = download.suggested_filename
        safe_name = re.sub(r'[^\w. -]', "_", filename).strip(". ")[:180]
        directory = o.evidence_dir.parent / "downloads"
        directory.mkdir(exist_ok=True)
        path = Path(mkdtemp(dir=directory)) / f"file-{safe_name or 'download'}"
        download.save_as(path)
        return DownloadedFile(filename, path, path.stat().st_size)
    except (BrowserError, OSError) as exc:
        raise ToolError(f"Could not capture a browser download after {caption!r}: {exc}", o.diagnose()) from exc


MAX_ROWS, MAX_COLS = 60, 14


def file_shot(o, path, caption, ok=True):
    """Evidence picture of a file's content (the rows of an .xlsx/.csv, as a table): what was imported or what Odoo exported.
    Drawn in a throw-away page of the same browser, saved with the step's other evidence. None for formats it cannot read."""
    path = Path(path)
    try:
        table = read_table(path)
    except Exception:                  # evidence is best effort: a file it cannot read must never fail the check that called it
        return None
    cut = len(table) > MAX_ROWS
    rows = "".join("<tr>" + "".join(f"<{'th' if i == 0 else 'td'}>{html.escape(c)}</{'th' if i == 0 else 'td'}>" for c in r[:MAX_COLS]) + "</tr>"
                   for i, r in enumerate(table[:MAX_ROWS]))
    page = o.page.context.new_page()
    try:
        page.set_content(f"<body style='font:14px sans-serif;margin:16px'><h3>{html.escape(path.name)} &mdash; {len(table) - 1} data rows"
                         f"{' (first %d shown)' % (MAX_ROWS - 1) if cut else ''}</h3><style>td,th{{border:1px solid #888;padding:4px 8px}}"
                         f"th{{background:#eee}}table{{border-collapse:collapse}}</style><table>{rows}</table></body>")
        data = page.screenshot(type="png", full_page=True)
    finally:
        page.close()
    digest = hashlib.sha1(data).hexdigest()
    if digest in o._shot_hashes:
        return None
    o._shot_hashes.add(digest)
    n = o.current["n"] if o.current else 0
    target = o.evidence_dir / f"s{n:02d}_{len(o._shot_hashes):03d}_file.png"
    target.write_bytes(data)
    item = {"path": str(target), "caption": caption, "ok": ok, "framed": False, "at": "file " + path.name}
    if o.current is not None:
        o.current["evidence"].append(item)
    return item
