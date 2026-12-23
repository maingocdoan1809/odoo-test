"""Capture a file delivered by a click in the current browser page."""
import hashlib
import html
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from .errors import ExpectFailed, ToolError, holds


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


def file_texts(path, name=None):
    """[(file name, every text in it)] of a downloaded .xlsx, .csv or .docx; a .zip answers with one entry per file inside."""
    path = Path(path)
    name = name or path.name
    suffix = name.casefold().rpartition(".")[2]
    if suffix == "zip":
        with zipfile.ZipFile(path) as archive, TemporaryDirectory() as folder:
            return [found for i, member in enumerate(m for m in archive.infolist() if not m.is_dir())
                    for found in file_texts(_unpacked(archive, member, Path(folder) / f"{i}-{Path(member.filename).name}"), member.filename)]
    if suffix == "docx":
        with zipfile.ZipFile(path) as document:
            body = document.read("word/document.xml").decode("utf-8")
        return [(name, html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", body))))]
    if suffix == "xlsx":
        from openpyxl import load_workbook
        book = load_workbook(path, data_only=True)
        return [(name, "\n".join(_cell(c) for sheet in book.worksheets for row in sheet.iter_rows(values_only=True) for c in row if _cell(c)))]
    return [(name, "\n".join(" ".join(row) for row in read_table(path)))]


def _unpacked(archive, member, target):
    target.write_bytes(archive.read(member))
    return target


class FileChecks:
    """Download a file with a visible button, then check what is inside it."""
    last_download = None

    def export_fields(self):
        """Labels in the export dialog: the fields available on the left and the ones chosen on the right."""
        dialog = self._export_dialog()
        read = lambda selector: [item.inner_text().strip() for item in self.visible(selector, dialog, timeout=1)]
        return {"available": read(".o_left_panel .o_tree_column > span.overflow-hidden"), "selected": read(".o_right_panel .o_export_field")}

    def export_add_all(self):
        """Move every top level field still on the left into the list of fields to export."""
        dialog = self._export_dialog()
        chosen = self.visible(".o_right_panel .o_export_field", dialog, timeout=1)
        buttons = self.visible(".o_left_panel .o_add_field:not(.o_inactive)", dialog, timeout=1)
        total = len(chosen) + len(buttons)
        for _ in buttons:
            self.visible(".o_left_panel .o_add_field:not(.o_inactive)", dialog, timeout=1)[0].click(timeout=3000)
        self.settle()
        labels = self.export_fields()["selected"]
        if len(labels) != total:
            raise ToolError(f"Expected {total} fields to export, the dialog lists {len(labels)}.", self.diagnose())
        return labels

    def _export_dialog(self):
        found = self.visible(".o_export_data_dialog", self.page)
        if len(found) != 1:
            raise ToolError("The export dialog is not open. Run action-menu with the Export item first.", self.diagnose())
        return found[0]

    def download_file(self, label):
        role = "button" if self.control.state(label)["visible"] else "menuitem"          # an entry of the open Print menu
        self.last_download = self.control.download(label, role=role)
        self.settle()
        return self.last_download.filename

    def expect_file(self, *, contains=None, absent=None, count=None, split=None, header=None, rows=None, filename=None):
        """The last downloaded file: texts that must be in it, texts that must not, how many files a .zip holds, and `split`:
        each of these texts is in exactly one file, and each file has exactly one of them. For .xlsx and .csv also `header`, the titles of
        the first row, and `rows`, how many records follow it.
        `filename`: a text the name of the file holds."""
        if self.last_download is None:
            raise ToolError("Download a file first, then check it.")
        found = file_texts(self.last_download.path, self.last_download.filename)
        text = "\n".join(body for _, body in found)
        wrong = [f"missing {t!r}" for t in contains or [] if not holds(text, t)] + [f"unexpected {t!r}" for t in absent or [] if holds(text, t)]
        if count is not None and len(found) != count:
            wrong.append(f"{len(found)} files, expected {count}")
        if filename is not None and filename not in self.last_download.filename:
            wrong.append(f"the file is named {self.last_download.filename!r}, expected {filename!r} in it")
        if header is not None or rows is not None:
            table = read_table(self.last_download.path)
            if header is not None and (table[0] if table else []) != header:
                wrong.append(f"the header is {table[0] if table else []}, expected {header}")
            if rows is not None and len(table) - 1 != rows:
                wrong.append(f"{len(table) - 1} records, expected {rows}")
        if split:
            owners = [[t for t in split if holds(body, t)] for _, body in found]
            if sorted(t for own in owners for t in own) != sorted(split) or any(len(own) != 1 for own in owners):
                wrong.append("each file must hold exactly one of the texts")
        actual = "; ".join(f"{name}: {' | '.join(body.split(chr(10)))[:300]}" for name, body in found)
        file_shot(self, self.last_download.path, f"Content of {self.last_download.filename}", ok=not wrong, table=[["File", "Content"], *map(list, found)])
        if wrong:
            raise ExpectFailed(f"{self.last_download.filename}: {', '.join(wrong)}", {"contains": contains, "absent": absent, "count": count, "split": split, "header": header, "rows": rows, "filename": filename}, actual)
        self._check("file", f"{self.last_download.filename}: {actual}", screenshot=False)
        return actual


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


def file_shot(o, path, caption, ok=True, table=None):
    """Evidence picture of a file's content (the rows of an .xlsx/.csv, as a table): what was imported or what Odoo exported.
    Drawn in a throw-away page of the same browser, saved with the step's other evidence. None for formats it cannot read."""
    path = Path(path)
    try:
        table = table or read_table(path)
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
        o.picture = o._shot_hashes[digest]
        return o.picture
    n = o.current["n"] if o.current else 0
    target = o.evidence_dir / f"s{n:02d}_{o.shots_before + len(o._shot_hashes) + 1:03d}_file.png"
    target.write_bytes(data)
    item = {"path": str(target), "caption": caption, "ok": ok, "framed": False, "at": "file " + path.name}
    o._shot_hashes[digest] = o.picture = item
    if o.current is not None:
        o.current["evidence"].append(item)
    return item
