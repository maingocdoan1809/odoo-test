"""Where parsed Basic Design pages live and how to find them: `<home>/workspaces/<ws>/bd/`.

    docs/<source without extension>/<sheet>.md   the pages
    cells/<slug>.json                            the workbook as `oqa bd read` saw it (checks the Ref cells)
    index.json                                   one entry per page: meta, technical field names, when it was stored
"""
import fnmatch
import re
import time
import unicodedata
from pathlib import Path

from .. import home, workspace
from ..errors import OqaError
from . import reader
from .bd_doc import problems, summary

EXCEL = (".xlsx", ".xlsm")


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


def files(ws, extra=None) -> list[dict]:
    """The Excel files under the registered folders (and `extra`): {root, source, path}. Backup, archive and Office lock files are skipped."""
    ignore = workspace.load(ws)["bd_ignore"] if "bd_ignore" in workspace.load(ws) else ["*bk*", "*backup*", "archive", "old", "~$*"]
    found = []
    for base in [*roots(ws), *([Path(extra)] if extra else [])]:
        if base.is_file():
            found.append({"root": str(base.parent), "source": base.name, "path": base})
            continue
        for path in sorted(base.rglob("*")):
            relative = path.relative_to(base)
            if path.suffix.lower() in EXCEL and path.is_file() and not any(fnmatch.fnmatch(part.lower(), pat) for part in relative.parts for pat in ignore):
                found.append({"root": str(base), "source": relative.as_posix(), "path": path})
    return found


def status(ws, extra=None) -> list[dict]:
    """Each file with its state: new (no page yet), changed (the workbook differs from what the pages were made from), parsed."""
    pages = load_index(ws)
    rows = []
    for item in files(ws, extra):
        digest = reader.sha256(item["path"])
        mine = [p for p in pages if p["source"] == item["source"] and p["root"] == item["root"]]
        state = "new" if not mine else "parsed" if all(p["sha256"] == digest for p in mine) else "changed"
        rows.append({**{k: item[k] for k in ("root", "source")}, "path": str(item["path"]), "state": state, "pages": len(mine)})
    return rows


def read(ws, file) -> dict:
    """Read a workbook and keep its cells so a draft can be checked against them. Returns {source, root, key, book}."""
    path = Path(file).expanduser().resolve()
    base = next((r for r in roots(ws) if path.is_relative_to(r)), path.parent)
    book = reader.read(path)
    source = path.relative_to(base).as_posix()
    key = slug(f"{base.name}_{source}")
    home.write_json(folder(ws) / "cells" / f"{key}.json", {**book, "source": source, "root": str(base)})
    return {"source": source, "root": str(base), "key": key, "book": book}


def cells_for(ws, meta) -> dict:
    for path in sorted((folder(ws) / "cells").glob("*.json")):
        data = home.read_json(path)
        if data and data["source"] == meta.get("source") and data["sha256"] == meta.get("sha256"):
            return data
    raise OqaError(f"No workbook was read for source {meta.get('source')!r} with that sha256. Run: oqa bd read FILE --ws {ws}")


def page_path(ws, meta) -> Path:
    return folder(ws) / "docs" / Path(meta["source"]).with_suffix("").as_posix() / f"{slug(meta['sheet'])}.md"


def submit(ws, text) -> dict:
    """Check a draft and store it as a page. Raises OqaError with every problem."""
    from .bd_doc import split_front_matter

    meta, _ = split_front_matter(text)
    book = cells_for(ws, meta)
    found = problems(text, book)
    if found:
        raise OqaError("Page rejected. Fix and submit again:\n" + "\n".join(found[:30]) + (f"\n... and {len(found) - 30} more" if len(found) > 30 else ""))
    target = page_path(ws, meta)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    relative = target.relative_to(folder(ws)).as_posix()
    entry = {"path": relative, "root": book["root"], "stored": time.time(), **summary(text)}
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


def search(ws, words, model=None, limit=10) -> list[dict]:
    """Pages ranked by how well they match every word: a hit in the screen name, model, menu or a field name counts most."""
    tokens = [fold(w) for w in words if w.strip()]
    ranked = []
    for entry in load_index(ws):
        if model and entry.get("model") != model:
            continue
        text = fold(read_page(ws, entry["path"]))
        head = fold(" ".join([entry["screen"], entry["title"], entry["model"], entry["menu"], entry["action"], *entry["fields"], *entry["labels"]]))
        if any(t not in text for t in tokens):
            continue
        score = sum(10 * (t in head) + min(text.count(t), 20) for t in tokens)
        lines = [ln.strip() for ln in read_page(ws, entry["path"]).splitlines() if tokens and any(t in fold(ln) for t in tokens) and not ln.startswith(("---", "format:", "sha256:"))]
        ranked.append((score, {**entry, "score": score, "matches": lines[:3]}))
    return [e for _, e in sorted(ranked, key=lambda r: -r[0])[:limit]]
