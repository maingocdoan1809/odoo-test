"""Read a workspace's shared BD index and return bounded, citable excerpts."""
import json
import math
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

from .. import OqaError, paths, workspace

_DOC = re.compile(r"(?<![\w])(?:d\d{4,5}|cr\d{4}|rp\d{4})(?:-mail)?(?![^\W_])", re.I)
_MESSAGE = re.compile(r"\b(?:com|err|wrn|inf|msg)_\d{2,5}\b", re.I)
_CELL_RANGE = re.compile(r"!\s*([A-Z]{1,3}\d{1,6})(?::([A-Z]{1,3}\d{1,6}))?", re.I)
_CLOSED = re.compile(r"\b(?:close[sd]?|dong|hoan thanh)\b|完了|クローズ")
_REPLY = re.compile(r"\b(?:reply|phan hoi|tra loi)\b|返信")
_CREATE = re.compile(r"\b(?:tao|dang ky|create|creation|new|register)\b|新規|作成")
_CREATE_SHEET = re.compile(r"新規|作成|\b(?:create|new|registration)\b")
_VALIDATION = ("bat buoc", "loi", "check", "validation", "required", "sequence", "debug", "default", "mặc định", "必須", "チェック")
_STOP = set("cho cua khi voi thong tin cac nhung trong mot hien dang gi can the bang va de co theo nao "
            "title role precondition steps expected data tao moi ky create new test check verify "
            "action management records record list form settings set open screen expected enter save "
            "manually luu tu tren gia tri".split())
_DEFAULT_STYLE = re.compile(r" \[[^\[\]\n]+ \(theme=[01]\)\]")
_INLINE_STYLE = re.compile(r"\[[^\[\]\n]+ \(((?:rgb|theme|indexed|auto)=[^()\[\]\n]+)\)\]")
_ASSET = re.compile(r"(?<=Ảnh nhúng: )media/([\w.-]+)")


def _fold(text):
    decomposed = unicodedata.normalize("NFD", text.casefold()).replace("đ", "d")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _words(text):
    return set(re.findall(r"[\w]{2,}", _fold(text)))


def _label_words(text):
    return {word.removesuffix("s") if word.isascii() and len(word) > 3 else word
            for word in _words(text) - _STOP}


def _quote_text(text):
    return " ".join(_DEFAULT_STYLE.sub("", text).casefold().split())


@lru_cache(maxsize=4)
def _load_index(path, _mtime, _size):
    return json.loads(path.read_text(encoding="utf-8"))


def _index_at(root):
    path = root / "current.index.json"
    info = path.stat()
    return _load_index(path, info.st_mtime_ns, info.st_size)


class Library:
    def __init__(self, root, model_map=()):
        self.root = Path(root)
        self.excerpts = self.root / "current.jsonl"
        if not self.excerpts.is_file():
            raise FileNotFoundError(f"missing {self.excerpts}")
        self.model_map = dict(model_map)
        self.index = _index_at(self.root)
        if not isinstance(self.index, dict) or not {"docs", "offsets", "terms"} <= self.index.keys():
            raise ValueError("invalid current.index.json")

    @classmethod
    def locate(cls, cfg):
        folder = cfg.get("bd_library")
        return cls(folder, cfg.get("bd_library_map") or {}) if folder else None

    def info(self):
        return {"path": str(self.root), "documents": len(self.index["docs"]),
                "chunks": len(self.index["offsets"]), "map": self.model_map}

    def match_models(self, actions, text):
        """Use action labels for mapped models even when a testcase sentence isn't a literal sitemap search."""
        query = _label_words(text)
        by_model = Counter()
        mapped = set(self.model_map.values())
        known = {a.get("model") for a in actions}
        named = {self.model_map.get(doc.casefold()) for doc in _DOC.findall(text)} & known & mapped
        for action in actions:
            model = action.get("model")
            if model not in mapped:
                continue
            name = str(action.get("name") or "")
            route = str(action.get("menu") or "").rsplit("/", 1)[-1]
            labels = _label_words(f"{name} {route} {model.rsplit('.', 1)[-1]}")
            hits = query & labels
            if hits:
                by_model[model] = max(by_model[model], len(hits))
        if not by_model:
            return named
        best = max(by_model.values())
        return named | {model for model, score in by_model.items() if score == best}

    def _offsets(self, documents):
        return {i for doc in documents for i in self.index["docs"].get(doc.casefold(), ())}

    def _read(self, positions):
        offsets = self.index["offsets"]
        with (self.root / "current.jsonl").open("rb") as stream:
            for pos in positions:
                stream.seek(offsets[pos])
                yield pos, json.loads(stream.readline())

    def _score(self, query, allowed, intent, closed_reply):
        terms = _words(query) - _STOP
        index = self.index
        total = len(index["offsets"])
        scores = Counter()
        expanded = terms | (_words(" ".join(_VALIDATION)) if intent and allowed is not None else set())
        if closed_reply:
            expanded |= _words("close closed hoan thanh phan hoi tra loi subject 返信 完了 クローズ")
        for token in sorted(expanded):
            hits = index["terms"].get(token, ())
            weight = math.log1p(total / max(1, len(hits)))
            if token not in terms:
                weight *= .4
            for hit in hits:
                if allowed is None or hit in allowed:
                    scores[hit] += weight
        for cell in {cell.casefold() for hit in _CELL_RANGE.findall(query) for cell in hit if cell}:
            for pos in index["terms"].get(cell, ()):
                if allowed is None or pos in allowed:
                    scores[pos] += 28
        if allowed is not None and not scores:
            scores.update(dict.fromkeys(allowed, 1))
        messages = {t.casefold() for t in _MESSAGE.findall(query)}
        if messages:
            common = self._offsets(["D04008"])
            for token in messages:
                for hit in common.intersection(index["terms"].get(token, ())):
                    scores[hit] += 30
        return scores

    def _snippet(self, record):
        doc, sheet, area = (record[k] for k in ("doc", "sheet", "area"))
        src = unquote(record["source"])
        if record.get("supplement"):
            src += " (verified supplemental source)"
        body = _INLINE_STYLE.sub(r"[\1]", _DEFAULT_STYLE.sub("", record["text"]))
        body = _ASSET.sub(lambda match: str(self.root / "media" / match.group(1)), body)
        return f"**{doc} | {sheet} | {area}**\nSource: {src}\n{body}"

    def context(self, models, query, *, max_chars):
        index = self.index
        explicit = {doc.casefold() for doc in _DOC.findall(query) if doc.casefold() in index["docs"]}
        mapped = {doc for doc, model in self.model_map.items() if model in models}
        docs = explicit | mapped
        allowed = self._offsets(docs) if docs else None
        case_text = _fold(query)
        intent = bool(_CREATE.search(case_text))
        closed_reply = bool(_CLOSED.search(case_text) and _REPLY.search(case_text))
        scores = self._score(query, allowed, intent, closed_reply)
        ordered = sorted(scores, key=lambda hit: (-scores[hit], hit))
        selected = []
        for pos, record in self._read(ordered[:180]):
            body = _fold(record["text"])
            sheet = _fold(record["sheet"])
            rank = scores[pos] + (5 if record["doc"].casefold() in explicit else 0)
            if intent and docs and _CREATE_SHEET.search(sheet):
                rank += 12
                if "mode debug" in body or "debug mode" in body:
                    rank += 13
                if "com_067" in body and "mail alias" not in body:
                    rank += 8
            if docs and ("xay ra loi" in body or _MESSAGE.search(body)):
                rank += 7 if intent else 2
            if closed_reply and _CLOSED.search(body) and _REPLY.search(body):
                rank += 22 + (10 if "subject" in body else 0)
            if not docs and scores[pos] < 5:
                continue
            selected.append((rank, pos, record))
        parts, seen = [], set()
        title = "### Relevant excerpts from the registered BD library"
        remaining = max_chars - len(title)
        ranked = sorted(selected, key=lambda row: (-row[0], row[1]))
        cited, covered = [], set()
        for row in ranked:
            doc = row[2]["doc"].casefold()
            if doc in explicit and doc not in covered:
                cited.append(row)
                covered.add(doc)
        for _, _, record in (cited + ranked):
            key = (record["doc"], record["sheet"], record["area"])
            text = self._snippet(record)
            if key in seen or len(text) + 2 > remaining:
                continue
            parts.append(text)
            seen.add(key)
            remaining -= len(text) + 2
            if len(parts) >= 8:
                break
        return "\n\n".join([title, *parts]) if parts else ""

    def has_quote(self, quote, ref=""):
        """Look up verbatim active text through the inverted index. History and metadata cannot be quoted."""
        needle = _quote_text(quote)
        if not needle:
            return False
        terms = _words(needle)
        postings = self.index["terms"]
        if not terms or any(word not in postings for word in terms):
            return False
        ordered = sorted(terms, key=lambda word: len(postings[word]))
        positions = set(postings[ordered[0]])
        for word in ordered[1:]:
            positions.intersection_update(postings[word])
        documents = [doc for doc in _DOC.findall(str(ref or "")) if doc.casefold() in self.index["docs"]]
        if documents:
            positions.intersection_update(self._offsets(documents))
        return any(needle in _quote_text(record["text"]) for _, record in self._read(sorted(positions)))


def configured(cfg):
    try:
        return Library.locate(cfg)
    except (OSError, ValueError, TypeError, KeyError) as err:
        raise OqaError(f"Cannot read registered BD library {cfg.get('bd_library')}: {err}") from err


def for_workspace(ws):
    return configured(paths.read_json(workspace.path(ws), {}) or {})


def register(ws, path, mappings=()):
    cfg = workspace.load(ws)
    root = Path(path).expanduser().resolve()
    model_map = dict(cfg.get("bd_library_map") or {}) if cfg.get("bd_library") == str(root) else {}
    for mapping in mappings:
        doc, equals, model = mapping.partition("=")
        if not equals or not re.fullmatch(r"[\w.-]+", model):
            raise OqaError(f"Use DOC=MODEL for a BD mapping: {mapping}")
        model_map[doc.casefold()] = model
    lib = configured({"bd_library": str(root), "bd_library_map": model_map})
    unknown = model_map.keys() - lib.index["docs"].keys()
    if unknown:
        raise OqaError(f"Unknown BD document(s): {', '.join(sorted(unknown))}")
    cfg.update(bd_library=str(root), bd_library_map=model_map)
    workspace.save(ws, cfg)
    return lib.info()
