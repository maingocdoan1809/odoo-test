"""What the `data` of a recipe may hold, and whether the case then looks at its own records or at everything in the database.

`none`     ranges that hold only the records of the case: a median or a rate would count real ones too. Those are hidden for the time of the
           case by writing `hide` (default: active = false)
`change`   existing records to change, one each; their old values are put back afterwards
`records`  records the case needs: `count` alike, or one for every item of `each`. Existing ones that fit are used, unless `reuse` is false; the
           others are created. `after`: fields written once more after creating, because Odoo's own create() overwrites them
`fill`     records to create until a list holds a little more than some full pages
`may_differ`  names of fields that may differ from what is written here: the case does not depend on them, or changes them itself
`from`     where the values come from, see origin.py
A value may be {"record": id} (a record created above, or one `field` of it) or {"pick": model, "domain", "field"} (an existing record, another
one each time; `as` gives it a name to use it again).
"""
import hashlib
import json
import re
from collections import Counter
from datetime import date

from . import moments

KEYS = {"none": {"model", "domain", "hide"}, "change": {"model", "domain", "values"}, "records": {"id", "model", "values", "count", "each", "reuse", "after"},
        "fill": {"model", "domain", "values", "page", "over"}}
NEEDED = {"none": {"model", "domain"}, "change": {"model", "domain", "values"}, "records": {"id", "model"}, "fill": {"model", "domain", "values", "page"}}
MODEL = re.compile(r"[a-z][a-z0-9_]*(\.[a-z0-9_]+)*\Z")
FIELD = re.compile(r"[a-z][a-z0-9_]*\Z")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9]{0,39}\Z")
LABEL = re.compile(r"\{(?:n|run|tag|num(?:[+-]\d{1,2})?)\}")
MOST = 20000
SAMPLE_DAY = date(2024, 2, 29)


def _domain_ok(domain):
    return isinstance(domain, list) and all(t in ("&", "|", "!") or isinstance(t, list) and len(t) == 3 and isinstance(t[0], str) for t in domain)


def _value_problem(value, known):
    if isinstance(value, list):
        return next((p for item in value if (p := _value_problem(item, known))), "")
    if not isinstance(value, dict):
        return ""
    if "record" in value:
        if value.keys() - {"record", "field"} or value["record"] not in known:
            return f"{value!r} must name a record listed before it"
    elif "pick" in value:
        if value.keys() - {"pick", "domain", "field", "as", "unique"} or not MODEL.match(str(value["pick"])) or not _domain_ok(value.get("domain", [])):
            return f"{value!r} must be {{pick: model, domain, field, as, unique}}"
    else:
        return f"{value!r} is not a value: use text, a number, {{record: id}} or {{pick: model}}"
    return "" if FIELD.match(value.get("field", "id")) else f"{value!r}: field is a technical name"


def _values_problem(values, known):
    if not isinstance(values, dict) or any(not FIELD.match(str(name)) for name in values):
        return "values must be an object of technical field names"
    return next((p for value in values.values() if (p := _value_problem(value, known))), "")


def amount(spec) -> int:
    return len(spec["each"]) if "each" in spec else spec.get("count", 1)


def _item_problem(part, item, known):
    if not isinstance(item, dict) or item.keys() - KEYS[part] or NEEDED[part] - item.keys():
        return f"needs {', '.join(sorted(NEEDED[part]))} and may have {', '.join(sorted(KEYS[part] - NEEDED[part])) or 'nothing else'}"
    if not MODEL.match(str(item["model"])):
        return "model must be a technical name such as res.partner"
    if "domain" in item and not _domain_ok(item["domain"]):
        return 'domain is an Odoo domain such as [["active", "=", false]]'
    for number in ("count", "page", "over"):
        if number in item and (type(item[number]) is not int or not 0 < item[number] <= MOST):
            return f"{number} must be a whole number from 1 to {MOST}"
    if part == "records":
        if not NAME.match(str(item["id"])) or item["id"] in known:
            return "id must be letters and digits, different from the ids before it"
        if "each" in item and ("count" in item or not isinstance(item["each"], list) or not item["each"]):
            return "each is a list with the values of every record, instead of count"
    after = item.get("after", ["id"])
    if not isinstance(after, list) or not after or not all(isinstance(name, str) and FIELD.match(name) for name in after):
        return "after is a list of technical field names of values"
    if "after" in item and set(after) - {name for row in [*item.get("each", [{}]), item.get("values", {})] for name in row}:
        return "after names a field that values does not write"
    if not isinstance(item.get("reuse", False), bool):
        return "reuse is true or false"
    if "hide" in item and (not item["hide"] or not isinstance(item["hide"], dict) or any(isinstance(v, (dict, list)) for v in item["hide"].values())):
        return "hide is an object with the plain values that take a record out of the range"
    rows = item.get("each", []) + ([item["values"]] if "values" in item else []) + ([item["hide"]] if "hide" in item else [])
    return next((p for values in rows if (p := _values_problem(values, known))), "")


def problems(data) -> list[str]:
    """Everything wrong with the `data` of a recipe."""
    if not isinstance(data, dict) or not data or data.keys() - KEYS.keys() - {"may_differ", "from"} or not data.keys() & KEYS.keys():
        return [f"data must be an object with some of {', '.join(KEYS)}"]
    found, known = [], set()
    changes = data.get("may_differ", [])
    if not isinstance(changes, list) or not all(isinstance(name, str) and FIELD.match(name) for name in changes):
        found.append("data.may_differ must be a list of technical field names")
    sources = data.get("from", {})
    if not isinstance(sources, dict) or not all(isinstance(names, list) and names and all(isinstance(n, str) for n in names) for names in sources.values()):
        found.append('data.from must be {"Sheet!C12": ["field"], "assumed: why": ["field"]}')
    for part in KEYS:
        items = data.get(part, [])
        if not isinstance(items, list) or part in data and not items:
            found.append(f"data.{part} must be a non-empty list")
            continue
        for number, item in enumerate(items, 1):
            if wrong := _item_problem(part, item, known):
                found.append(f"data.{part} {number}: {wrong}")
            elif part == "records":
                known.add(item["id"])
    if not found:
        try:
            moments.resolve({part: rows for part, rows in data.items() if part != "from"}, SAMPLE_DAY)
        except ValueError as error:
            found.append(f"data: {error}")
    return found


def summary(data) -> dict[str, int]:
    """{model: records created}, for the user who approves it. A changed record counts under `model (changed)`."""
    made = Counter()
    for spec in (data or {}).get("records", []):
        made[spec["model"]] += amount(spec)
    for spec in (data or {}).get("change", []):
        made[f"{spec['model']} (changed)"] += 1
    for spec in (data or {}).get("fill", []):
        made[f"{spec['model']} (up to {spec['page']} more)"] += 1
    return dict(made)


def labels(recipe, prefix) -> list[list[str]]:
    """For every entry of `records`, the text fields that only are a label: made up by the script and looked for by none of its commands. An
    existing record may have any other text there."""
    said = json.dumps([recipe["commands"], recipe.get("cleanup", [])], ensure_ascii=False)

    def free(value):
        if not isinstance(value, str):
            return False
        tokens, ours = LABEL.findall(value), bool(prefix) and value.startswith(prefix)
        parts = [part for part in LABEL.split(value) if part.strip()]
        return bool(tokens or ours) and not (ours and prefix in said) and not any(part in said for part in parts[:1]) and not any(t in said for t in tokens if t != "{n}")
    found = []
    for spec in (recipe.get("data") or {}).get("records", []):
        rows = [{**spec.get("values", {}), **row} for row in spec.get("each") or [{}]]
        found.append(sorted({name for row in rows for name in row if all(free(other[name]) for other in rows if name in other)}))
    return found


def key(data) -> str:
    """The same for cases that need exactly the same data."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:10]
