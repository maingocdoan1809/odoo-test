"""Give each case the relevant BD sections, Excel source context, and message IDs."""
import re
from . import library as bd_library, manifest as bd_manifest, source

_TOPIC_RE = re.compile(r"^## \[Topic:\s*([^\]]+)\]\s*$", re.M)
_MSG_ID_RE = re.compile(r"\b(?:COM|ERR|WRN|INF|MSG)_\d{2,5}\b")
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_\u3040-\u30ff\u4e00-\u9fff\u00c0-\u024f\u1e00-\u1eff]{2,}")

_TOPIC_HINTS = {
    "mail": {"mail", "email", "sender", "from", "to", "cc", "bcc", "alias", "送信", "メール", "宛先", "承認", "approval", "reply"},
    "logic": {"sla", "status", "stage", "time", "waiting", "survey", "cron", "auto", "close", "ステータス", "時間", "アンケート", "放置"},
    "pop-up": {"popup", "pop-up", "dialog", "modal", "related", "issue", "release", "change", "knowledge", "ポップアップ", "関連", "起票"},
    "import": {"import", "csv", "xlsx", "upload", "インポート", "取込"},
}


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "")}


def parse_screen_md(text: str):
    """Split a screen .md into (core_without_frontmatter, {topic_name: topic_body})."""
    body = text
    if body.startswith("---\n"):
        end = body.find("\n---\n", 4)
        if end != -1:
            body = body[end + 5:]
    matches = list(_TOPIC_RE.finditer(body))
    if not matches:
        return body.strip(), {}
    core = body[:matches[0].start()].strip()
    topics = {}
    for i, m in enumerate(matches):
        name = m.group(1).strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        topics[name] = body[start:end].strip()
    return core, topics


def _topic_matches(topic_name: str, topic_body: str, query_tokens: set[str]) -> int:
    if not query_tokens:
        return 0
    low_name = topic_name.lower()
    score = 0
    for key, hints in _TOPIC_HINTS.items():
        if key in low_name:
            score += 3 * len(query_tokens & hints)
    score += 2 * len(query_tokens & _tokens(topic_name))
    score += min(4, len(query_tokens & _tokens(topic_body[:2000])))
    return score


def lookup_messages(ws: str, msg_ids: set[str], max_items: int = 15) -> list[str]:
    if not msg_ids:
        return []
    msg_file = source.message_file(ws)
    if msg_file is None:
        return []
    out = []
    for line in msg_file.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if any(f"`{mid}`" in line or mid in line for mid in msg_ids):
            out.append(line)
            if len(out) >= max_items:
                break
    return out


def slice_for_case(ws: str, models, query_text: str = "", *, max_chars: int = 10000, library=None) -> str:
    """Build the compact BD slice (Core + matched Topics + matched Message IDs) for the given models and query."""
    screens_dir = bd_manifest.knowledge_dir(ws) / "bd" / "screens"
    model_names = sorted({m for m in (models or []) if m})
    manifest = bd_manifest.load_manifest(ws)
    lib = library if library is not None else bd_library.for_workspace(ws)
    indexed = lib.context(model_names, query_text, max_chars=max_chars) if lib else ""
    qtoks = _tokens(query_text)
    chunks = []
    seen_msg_ids = set(_MSG_ID_RE.findall(query_text or ""))

    for model in model_names:
        if not re.fullmatch(r"[\w.-]+", model):
            continue
        md_file = screens_dir / f"{model}.md"
        if not md_file.is_file() or not source.usable_compact(manifest, model):
            continue
        raw = md_file.read_text(encoding="utf-8-sig", errors="replace")
        core, topics = parse_screen_md(raw)
        seen_msg_ids.update(_MSG_ID_RE.findall(core))
        parts = [f"### BD: {model}", core]
        scored_topics = [( _topic_matches(tname, tbody, qtoks), tname, tbody) for tname, tbody in topics.items()]
        for score, tname, tbody in sorted(scored_topics, key=lambda x: x[0], reverse=True):
            if score >= 3:
                parts.append(f"#### [Topic: {tname}]\n{tbody}")
                seen_msg_ids.update(_MSG_ID_RE.findall(tbody))
        chunks.append("\n\n".join(parts))

    msgs = lookup_messages(ws, seen_msg_ids)
    if msgs:
        chunks.append("### Referenced BD Messages\n" + "\n".join(msgs))

    original = source.context_for_case(ws, model_names, query_text, max_chars=max_chars * 3 // 5)
    if original:
        chunks.insert(0, "### Excel source context by cell\n" + original)
    text = "\n\n".join(c for c in (indexed, *chunks) if c.strip())
    if len(text) > max_chars:
        text = text[:max_chars] + "\n(cut: BD slice budget)"
    return text
