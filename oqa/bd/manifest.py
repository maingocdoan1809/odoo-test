"""Discover Basic Design (BD) files across versioned folders, track sha256 (hashBD), and detect stale screens."""
import fnmatch
import hashlib
import re
import time
from pathlib import Path

from .. import paths, workspace
from ..odoo import sitemap

BD_EXTENSIONS = {".xlsx", ".xlsm", ".md", ".txt", ".docx"}
DEFAULT_IGNORE = ["*bk*", "*backup*", "archive", "old", "~$*"]
DEFAULT_PRIORITY = ["Maintenance", "VersionUp", "Phase3", "Phase2", "Phase1"]


def knowledge_dir(ws):
    return paths.ws_dir(ws) / "knowledge"


def manifest_path(ws):
    return knowledge_dir(ws) / "manifest.json"


def file_hash(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _ignored(path: Path, patterns) -> bool:
    parts = [p.lower() for p in path.parts]
    name = path.name.lower()
    for pat in patterns or DEFAULT_IGNORE:
        pl = pat.lower()
        if fnmatch.fnmatch(name, pl) or any(fnmatch.fnmatch(part, pl) for part in parts):
            return True
    return False


def extract_doc_id(path: Path) -> str:
    """Stable document ID across version folders (e.g. D0005, D0007, D0007_mail, D04008, or normalized stem)."""
    stem = path.stem.strip()
    # Pick the most specific screen/batch/report ID (last match beats document-type prefix like D04012_)
    codes = re.findall(r"(?:^|_)(D\d{3,5}|CR\d{3,5}|RP\d{3,5})(?=_|$)", stem, re.I)
    if codes:
        code = codes[-1].upper()
        # Distinguish sub-panel docs sharing the same screen code (e.g. D0007_チケット明細_メール vs D0007_チケット詳細)
        if re.search(r"(?:メール|mail)", stem, re.I) and not re.search(r"(?:メールtoチケット|mail2ticket|メール明細|メール承認|メールテンプレート)", stem, re.I):
            return f"{code}_mail"
        return code
    return re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_") or stem


def infer_role(path: Path) -> str:
    name = path.stem.lower()
    if any(k in name for k in ("メッセージ一覧", "message list", "messages")):
        return "shared_messages"
    if any(k in name for k in ("共通機能", "_common_", "common_")):
        return "shared_common"
    if any(k in name for k in ("権限設計", "authorization", "permission")):
        return "shared_permissions"
    if any(k in name for k in ("バッチ", "batch", "cr00")):
        return "batch"
    if any(k in name for k in ("一覧", "_list", "list_")):
        return "list"
    if any(k in name for k in ("新規", "_new", "create")):
        return "new"
    if any(k in name for k in ("メール", "mail")) and any(k in name for k in ("明細", "詳細", "detail")):
        return "panel"
    if any(k in name for k in ("詳細", "明細", "detail")):
        return "detail"
    return "screen"


def _version_tuple(path: Path):
    m = re.search(r"ver(?:sion)?[._-]?(\d+(?:\.\d+)*)", str(path), re.I)
    if not m:
        return ()
    return tuple(int(x) for x in m.group(1).split("."))


def version_rank(path: Path, priority=None):
    """Higher tuple wins: (folder_priority, semver_in_path, mtime)."""
    prio_list = list(priority or DEFAULT_PRIORITY)
    s = str(path).lower()
    folder_score = 0
    for idx, token in enumerate(prio_list):
        if token.lower() in s:
            folder_score = len(prio_list) - idx
            break
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (folder_score, _version_tuple(path), mtime)


def scan_bd_roots(roots, ignore=None, version_priority=None):
    """Recursively scan BD roots, group by doc_id, and pick the latest version for each doc."""
    candidates = {}
    for raw in roots or []:
        p = Path(raw)
        files = [p] if p.is_file() else (list(p.rglob("*")) if p.is_dir() else [])
        for f in files:
            if not f.is_file() or f.suffix.lower() not in BD_EXTENSIONS or _ignored(f, ignore):
                continue
            doc_id = extract_doc_id(f)
            rank = version_rank(f, version_priority)
            prev = candidates.get(doc_id)
            if prev is None or rank > prev[0]:
                candidates[doc_id] = (rank, f)
    out = {}
    for doc_id, (_, f) in sorted(candidates.items()):
        out[doc_id] = {
            "id": doc_id,
            "path": str(f),
            "name": f.name,
            "role": infer_role(f),
            "sha256": file_hash(f),
        }
    return out


def load_manifest(ws):
    return paths.read_json(manifest_path(ws), {
        "schema": 1, "updated_at": "", "sitemap_hashes": {}, "bd_files": {}, "screens": {}, "shared": {},
    })


def save_manifest(ws, data):
    data = {**data, "schema": 1, "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    paths.write_json(manifest_path(ws), data)
    return data


def status(ws, profile="admin"):
    """Compare live BD roots and sitemap hashes against manifest.json."""
    ws_data = workspace.load(ws)
    manifest = load_manifest(ws)
    live_bd = scan_bd_roots(ws_data.get("bd_roots"), ws_data.get("bd_ignore"), ws_data.get("bd_version_priority"))
    old_bd = manifest.get("bd_files") or {}

    new_files = sorted(k for k in live_bd if k not in old_bd)
    removed_files = sorted(k for k in old_bd if k not in live_bd)
    changed_files = sorted(k for k in live_bd if k in old_bd and live_bd[k]["sha256"] != old_bd[k].get("sha256"))

    smap = sitemap.load(ws, profile) or {}
    live_smap_hash = sitemap.sitemap_hash(smap)
    stale_screens, fresh_screens = [], []
    for model, info in sorted((manifest.get("screens") or {}).items()):
        recorded = info.get("bd_hashes") or {}
        bd_changed = any(
            doc_id not in live_bd or live_bd[doc_id]["sha256"] != old_hash
            for doc_id, old_hash in recorded.items()
        )
        smap_changed = bool(live_smap_hash and info.get("sitemap_hash") and info["sitemap_hash"] != live_smap_hash)
        file_missing = not (paths.ws_dir(ws) / info.get("file", "")).is_file()
        if bd_changed or smap_changed or file_missing:
            stale_screens.append({"model": model, "bd_changed": bd_changed, "sitemap_changed": smap_changed, "missing": file_missing})
        else:
            fresh_screens.append(model)

    return {
        "ws": ws,
        "bd_count": len(live_bd),
        "new_files": new_files,
        "changed_files": changed_files,
        "removed_files": removed_files,
        "fresh_screens": fresh_screens,
        "stale_screens": stale_screens,
        "sitemap_hash": live_smap_hash,
        "bd_files": live_bd,
    }
