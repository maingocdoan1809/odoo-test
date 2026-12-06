"""Capture evidence from the still-open Playwright page after a script run."""
import json


def capture(live, *, suffix=""):
    snapshot = live.o.diagnose()
    if set(snapshot) == {"error"}:
        return {"unavailable": snapshot["error"]}
    try:
        scope = live.o.scope()
        target = scope.locator("body") if scope is live.page else scope
        snapshot["accessibility"] = target.aria_snapshot(timeout=1000)[:8000]
    except Exception:
        pass
    result = {"page": snapshot}
    image = live.out / f"inspection-{live.runs}{suffix}.jpg"
    try:
        live.page.screenshot(path=str(image), type="jpeg", quality=80, timeout=3500)
        result["image"] = str(image.resolve())
    except Exception:
        pass
    return result


def text_for_agent(inspection, error):
    page = inspection.get("page")
    if not page:
        return inspection.get("unavailable") or error or "Playwright inspection unavailable"
    limits = {"dialogs": 2000, "notifications": 1200, "fields": 3300, "buttons": 2000,
              "controls": 3500, "accessibility": 4000}
    if page.get("dialogs"):
        keys = ("invalid", "notifications", "fields", "buttons", "accessibility", "controls", "rows", "pager")
        lines = [
            "Active dialog (fields, buttons and accessibility are scoped to it): " + page["dialogs"][-1],
            *[f"{key}: {json.dumps(page[key], ensure_ascii=False, separators=(',', ':'))[:limits.get(key, 800)]}"
              for key in keys if page.get(key)],
        ]
        if page.get("location"):
            lines.append("Odoo screen location (the form model may be behind the dialog): " + page["location"][:800])
        return "\n".join(lines)
    return "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)[:limits.get(key, 800)]}"
                     for key, value in page.items())
