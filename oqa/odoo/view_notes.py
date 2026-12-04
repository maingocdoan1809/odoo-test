"""Compact field descriptions for Odoo sitemap readers."""


def describe_field(f, name=None):
    flags = []
    for mod in ("required", "readonly", "invisible"):
        value = f.get(mod)
        if value in (True, "1", "True", "true"):
            flags.append(mod)
        elif value and value not in ("0", "False", "false"):
            flags.append(f"{mod} if `{value}`")
    relation = f" -> {f['relation']}" if f.get("relation") else ""
    if f.get("domain") and f["domain"] != "[]":
        relation += f" (choices limited by `{f['domain']}`)"
    selection = ", ".join(f"{k}={v}" for k, v in f.get("selection", [])[:12])
    return f"- {name or f['name']} | {f['label']} | {f['type']}{relation} | {'; '.join(flags) or '-'}" + (
        f" options: {selection}" if selection else "")
