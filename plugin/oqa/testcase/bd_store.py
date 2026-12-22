"""Where parsed Basic Design pages live and how to find them: `<home>/workspaces/<ws>/bd/`.

    docs/<workbook key>/<sheet>-<hash>.md        the pages
    cells/<workbook key>.json                    the workbook as `oqa bd read` saw it (checks the Ref cells)
    index.json                                   one entry per page: meta, technical field names, when it was stored
"""
import fnmatch
import hashlib
import re
import time
import unicodedata
from pathlib import Path

from .. import home, workspace
from ..errors import OqaError
from . import reader
from .bd_doc import problems, references, summary
from .validate import Cells


def folder(ws) -> Path:
    path = home.workspace_dir(ws) / "bd"
    path.mkdir(parents=True, exist_ok=True)
    return path


def slug(text) -> str:
    return re.sub(r"[^\w.-]+", "_", unicodedata.normalize("NFC", str(text))).strip("_") or "x"


def load_index(ws) -> list[dict]:
    return home.read_json(folder(ws) / "index.json", []) or []


def roots(ws) -> list[Path]:
    return [Path(r) for r in workspace.load(ws)["bd_roots"]]


def register(ws, path):
    data = workspace.load(ws)
    base = Path(path).expanduser().resolve()
    if not base.exists():
        raise OqaError(f"{base} does not exist.")
    if not base.is_dir() and base.suffix.lower() not in reader.EXCEL:
        raise OqaError("Choose a folder or an Excel Basic Design file (.xlsx or .xlsm).")
    if str(base) not in data["bd_roots"]:
        data = {**data, "bd_roots": [*data["bd_roots"], str(base)]}
        home.write_json(workspace.path(ws), data)
    return data["bd_roots"]


def files(ws) -> list[dict]:
    """The Excel files under the registered folders: {root, source, path}. Backup, archive and Office lock files are skipped."""
    ignore = workspace.load(ws).get("bd_ignore", ["*bk*", "*backup*", "archive", "old", "~$*"])
    found, seen = [], set()
    for base in roots(ws):
        base = base.expanduser().resolve()
        if base.is_file():
            if base.suffix.lower() in reader.EXCEL and base not in seen:
                found.append({"root": str(base.parent), "source": base.name, "path": base})
                seen.add(base)
            continue
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(base)
            if path not in seen and path.suffix.lower() in reader.EXCEL and path.is_file() and not any(fnmatch.fnmatch(part.lower(), pat) for part in relative.parts for pat in ignore):
                seen.add(path)
                found.append({"root": str(base), "source": relative.as_posix(), "path": path})
    return found


def workbook_key(root, source):
    return hashlib.sha256(str(Path(root) / source).encode("utf-8")).hexdigest()[:24]


def cached(ws, key):
    return home.read_json(folder(ws) / "cells" / f"{home.valid_name(key)}.json")


def status(ws, digests=None) -> list[dict]:
    """A workbook is complete only if each sheet was submitted or explicitly skipped for this version."""
    pages = load_index(ws)
    rows = []
    for root in roots(ws):
        if not root.exists():
            rows.append({"root": str(root), "source": root.name, "path": str(root), "key": "", "state": "missing",
                         "pages": 0, "pending": [], "skipped": {}})
    for item in files(ws):
        key = workbook_key(item["root"], item["source"])
        digest = source_digest(item["path"], digests)
        book = cached(ws, key)
        mine = [p for p in pages if p["key"] == key]
        current = [p for p in mine if p["sha256"] == digest and (folder(ws) / p["path"]).is_file()]
        pending, skipped = [], {}
        if book and book["sha256"] == digest:
            skipped = book.get("skipped", {})
            done = {p["sheet"] for p in current} | set(skipped)
            pending = [s["name"] for s in book["sheets"] if s["name"] not in done]
            state = "partial" if pending else "parsed"
        else:
            state = "changed" if mine or book else "new"
        rows.append({"root": item["root"], "source": item["source"], "path": str(item["path"]), "key": key,
                     "state": state, "pages": len(current), "pending": pending, "skipped": skipped})
    return rows


def read(ws, file) -> dict:
    """Use a stable key per workbook, even when different roots contain identically named sources."""
    path = Path(file).expanduser().resolve()
    base = next((r if r.is_dir() else r.parent for r in roots(ws) if path.is_relative_to(r)), path.parent)
    book = reader.read(path)
    source = path.relative_to(base).as_posix()
    key = workbook_key(base, source)
    previous = cached(ws, key) or {}
    skipped = previous.get("skipped", {}) if previous.get("sha256") == book["sha256"] else {}
    home.write_json(folder(ws) / "cells" / f"{key}.json", {**book, "source": source, "root": str(base), "skipped": skipped})
    return {"source": source, "root": str(base), "key": key, "book": book}


def source_digest(path, digests=None):
    if digests is None:
        digests = {}
    if path not in digests:
        try:
            digests[path] = reader.sha256(path)
        except OSError as error:
            raise OqaError(f"Cannot read Basic Design file {path}: {error}") from error
    return digests[path]


def _fresh(book, digests=None):
    path = Path(book["root"]) / book["source"]
    return path.is_file() and source_digest(path, digests) == book["sha256"]


def cells_for(ws, meta, key=None) -> dict:
    paths = [folder(ws) / "cells" / f"{home.valid_name(key)}.json"] if key else (folder(ws) / "cells").glob("*.json")
    matches = []
    for path in paths:
        data = home.read_json(path)
        if data and data["source"] == meta.get("source") and data["sha256"] == meta.get("sha256"):
            matches.append(data)
    if not matches:
        raise OqaError(f"No workbook was read for source {meta.get('source')!r} with that sha256. Run: oqa bd read FILE --ws {ws}")
    if len(matches) > 1:
        raise OqaError("Several roots match this workbook. Submit with --key KEY from the read command.")
    if not _fresh(matches[0]):
        raise OqaError(f"Workbook changed or missing. Run: oqa bd read FILE --ws {ws}")
    return matches[0]


def skip(ws, key, sheet, reason):
    book = cached(ws, key)
    if not book or not _fresh(book):
        raise OqaError("Read the current workbook before skipping a sheet.")
    if sheet not in {s["name"] for s in book["sheets"]} or not reason.strip():
        raise OqaError("Choose an existing sheet and give a reason.")
    if any(p["key"] == key and p["sheet"] == sheet and p["sha256"] == book["sha256"] for p in load_index(ws)):
        raise OqaError("This sheet already has a page for this version.")
    book.setdefault("skipped", {})[sheet] = reason.strip()
    home.write_json(folder(ws) / "cells" / f"{key}.json", book)


def page_path(ws, meta, key) -> Path:
    sheet_id = hashlib.sha256(meta["sheet"].encode("utf-8")).hexdigest()[:10]
    return folder(ws) / "docs" / key / f"{slug(meta['sheet'])[:48]}-{sheet_id}.md"


def submit(ws, text, key=None) -> dict:
    """Check a draft and store it as a page. Raises OqaError with every problem."""
    from .bd_doc import split_front_matter

    meta, _ = split_front_matter(text)
    book = cells_for(ws, meta, key)
    key = workbook_key(book["root"], book["source"])
    found = problems(text, book)
    if found:
        raise OqaError("Page rejected. Fix and submit again:\n" + "\n".join(found[:30]) + (f"\n... and {len(found) - 30} more" if len(found) > 30 else ""))
    target = page_path(ws, meta, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    relative = target.relative_to(folder(ws)).as_posix()
    if meta["sheet"] in book.get("skipped", {}):
        del book["skipped"][meta["sheet"]]
        home.write_json(folder(ws) / "cells" / f"{key}.json", book)
    entry = {"key": key, "path": relative, "root": book["root"], "stored": time.time(), **summary(text)}
    index = [e for e in load_index(ws) if e["path"] != relative]
    home.write_json(folder(ws) / "index.json", sorted([*index, entry], key=lambda e: e["path"]))
    return entry


def read_page(ws, relative) -> str:
    target = (folder(ws) / relative).resolve()
    if not target.is_relative_to(folder(ws).resolve()) or target.suffix != ".md" or not target.is_file():
        raise OqaError(f"No page {relative!r}. List them: oqa bd search --ws {ws} \"\"")
    return target.read_text(encoding="utf-8")


def fold(text) -> str:
    text = unicodedata.normalize("NFKD", str(text).replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _current(ws, entry, digests=None):
    return _fresh(entry, digests) and (folder(ws) / entry["path"]).is_file()


def current_pages(ws, digests=None):
    """Exclude stale pages from all new analyses. Check a source only once per lookup."""
    if digests is None:
        digests = {}
    for entry in load_index(ws):
        if _current(ws, entry, digests):
            yield entry


def show(ws, relative, pages=None):
    page = next((p for p in (load_index(ws) if pages is None else pages) if p["path"] == relative), None)
    if not page or (pages is None and not _current(ws, page)):
        raise OqaError(f"Unknown or outdated BD page {relative!r}. Run: oqa bd status --ws {ws}")
    text = read_page(ws, relative)
    book = cached(ws, page["key"])
    if not book or book["sha256"] != page["sha256"] or problems(text, book, {k: page[k] for k in ("source", "sheet")}):
        raise OqaError(f"Invalid BD page {relative!r}. Read and submit it again.")
    cells = Cells(book)
    return {"page": page, "text": text, "refs": {ref: cells.text(ref) for ref in references(text)}}


def search(ws, words, model=None, limit=10, action=None) -> list[dict]:
    """Pages ranked by how well they match every word: a hit in the screen name, model, menu or a field name counts most."""
    tokens = [fold(w) for w in words if w.strip()]
    ranked = []
    for entry in current_pages(ws):
        if (model and entry.get("model") != model) or (action and entry.get("action") != action):
            continue
        original = read_page(ws, entry["path"])
        text = fold(original)
        head = fold(" ".join([entry["screen"], entry["title"], entry["model"], entry["menu"], entry["action"], *entry["fields"], *entry["labels"]]))
        if any(t not in text for t in tokens):
            continue
        score = sum(10 * (t in head) + min(text.count(t), 20) for t in tokens)
        lines = [ln.strip() for ln in original.splitlines() if tokens and any(t in fold(ln) for t in tokens) and not ln.startswith(("---", "format:", "sha256:"))]
        ranked.append((score, {**entry, "score": score, "matches": lines[:3]}))
    return [e for _, e in sorted(ranked, key=lambda r: -r[0])[:limit]]
