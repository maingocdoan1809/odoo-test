"""Seed an editable opening command only when the first screen is known for this profile."""
import re

from .. import home
from ..odoo import sitemap
from . import check


def _menu_action(text, actions):
    """Older analyses can name an exact menu path in their first step."""
    path = re.sub(r"^(?:mở|open)\s+(?:menu\s+)?", "", text.strip(), flags=re.I)
    path = re.sub(r"\s*[>/]\s*", "/", path).casefold()
    matches = [row for row in actions if row.get("menu") and row["menu"].casefold() == path]
    return matches[0].get("xmlid") if len(matches) == 1 else None


def opening(case, actions):
    step = case["steps"][0]
    xmlid = case.get("entry_action") or _menu_action(step["action"], actions)
    if not xmlid or not any(row.get("xmlid") == xmlid for row in actions):
        return None
    recipe = {"format": check.FORMAT, "case": case["id"], "handoff": True, "expected": [],
              "commands": [{"id": "open_screen", "step": step["n"], "op": "open", "args": {"action": xmlid}}]}
    return None if check.problems(recipe, case) else recipe


def seed(folder, analysis, ws, env, profile):
    actions = (sitemap.load(ws, env, profile) or {}).get("actions", [])
    for case in analysis["cases"]:
        if case["verdict"] == "ready" and actions and home.NAME.fullmatch(case["id"]):
            recipe = opening(case, actions)
            if recipe:
                home.write_json(folder / "recipes" / (case["id"] + ".json"), recipe)
