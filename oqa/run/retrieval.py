"""Topic-based retrieval for approved workspace knowledge and verified Setup Recipes."""
import re

from .. import paths, store

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_\u3040-\u30ff\u4e00-\u9fff\u00c0-\u024f\u1e00-\u1eff]{2,}")


def _tokens(text: str) -> set[str]:
    return {t.lower() for t in _TOKEN_RE.findall(text or "")}


def load_recipes(ws: str, models=None) -> list[dict]:
    """Read verified Setup Recipes from knowledge/recipes/<model>.md."""
    rdir = paths.ws_dir(ws) / "knowledge" / "recipes"
    if not rdir.is_dir():
        return []
    wanted = {m for m in (models or []) if m}
    out = []
    for f in sorted(rdir.glob("*.md")):
        model = f.stem
        if wanted and model not in wanted:
            continue
        text = f.read_text(encoding="utf-8-sig", errors="replace").strip()
        if text:
            out.append({"model": model, "text": text, "kind": "recipe"})
    return out


def save_recipe(ws: str, model: str, text: str):
    path = paths.ws_dir(ws) / "knowledge" / "recipes" / f"{model}.md"
    paths.write_text(path, text.strip() + "\n")
    return path


def search_knowledge(ws: str, *, models=None, screens=None, query_text: str = "", limit: int = 20, max_chars: int = 6000):
    """Search and rank approved workspace knowledge + Setup Recipes by model, screen, and topic keywords."""
    model_set = {m for m in (models or []) if m}
    screen_set = {s for s in (screens or []) if s}
    qtoks = _tokens(query_text)

    scored = []
    for k in store.knowledge(ws, "approved"):
        km, ks = k.get("model") or "", k.get("screen") or ""
        # Keep items matching model/screen, or general items with keyword overlap
        model_hit = bool(km and km in model_set)
        screen_hit = bool(ks and ks in screen_set)
        if (km and not model_hit) and (ks and not screen_hit):
            continue
        text = k.get("text") or ""
        tok_hits = len(qtoks & _tokens(f"{km} {ks} {text}")) if qtoks else 0
        if not model_hit and not screen_hit and qtoks and tok_hits == 0:
            continue
        score = (5 if model_hit else 0) + (5 if screen_hit else 0) + 2 * tok_hits
        scored.append((score, k.get("created") or 0, f"- {text}"))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    lines = []
    used = 0
    for r in load_recipes(ws, model_set):
        block = f"### Setup Recipe: {r['model']}\n{r['text']}"
        if used + len(block) > max_chars:
            block = block[: max(200, max_chars - used)]
        lines.append(block)
        used += len(block) + 2
        if used >= max_chars:
            break

    for _, _, bullet in scored[:limit]:
        if used + len(bullet) + 1 > max_chars:
            break
        lines.append(bullet)
        used += len(bullet) + 1

    return "\n".join(lines)
