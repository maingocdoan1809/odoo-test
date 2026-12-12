"""Connect a verdict to individual approved steps and checks from this execution."""
import re
from collections import defaultdict
from difflib import SequenceMatcher


_INLINE_MARKER = re.compile(r"[ \t]+(?=CHECK \d+ \[[^\]\r\n]+\]:|AUDIT (?:SETUP|ACTION|CHECK):)")


def separate_reply_markers(answer):
    """Accept structured verdict replies that a terminal or agent wrapped onto one line."""
    lines = []
    fenced = False
    for line in answer.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith(("VERDICT ", "VERDICT:", "CHECK ", "AUDIT ")):
            lines.extend(_INLINE_MARKER.split(line))
            continue
        lines.append(line)
    return "\n".join(lines)


def approved_expectations(steps):
    return {step["n"]: step["expected"] for step in steps if isinstance(step.get("expected"), str)
            and step["expected"].strip()}


def catalog(result, expectations):
    by_step = defaultdict(list)
    actions = defaultdict(list)
    for step in result.get("steps", []):
        number = step["n"]
        if number not in expectations:
            continue
        items = by_step[number]
        for check in step.get("checks", []):
            items.append((f"S{number}.C{len(items) + 1}", check.get("detail", "")))
        if step.get("status") == "FAIL" and step.get("error"):
            items.append((f"S{number}.FAIL", step["error"]))
        for opened in step.get("embedded_opens", []):
            actions[number].append((f"S{number}.A{len(actions[number]) + 1}",
                                    f"Opened {opened['field']} {opened['kind']} {opened['position']}: {opened['record']}"))
    # A preparation step may repeat for every fixture. Keep the final checks in the prompt.
    return {n: items[-24:] + actions[n][-6:] for n, items in by_step.items()}


_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "nhất": 1, "hai": 2, "ba": 3, "tư": 4, "năm": 5,
}


def _opened_row_positions(expected):
    """Read explicit opened-from-row positions in approved Vietnamese or English text."""
    text = " ".join(expected.casefold().split())
    terms = (
        r"\bmở từ dòng thứ (nhất|hai|ba|tư|năm|\d+)\b",
        r"\bopen(?:ed|s)?[^.!?]{0,60}?\bfrom (?:the )?(first|second|third|fourth|fifth) row\b",
        r"\bopen(?:ed|s)?[^.!?]{0,60}?\bfrom (?:the )?row (\d+)\b",
    )
    return {_ORDINALS[value] if value in _ORDINALS else int(value)
            for pattern in terms for value in re.findall(pattern, text)}


def instructions(expectations, checks):
    if not expectations:
        return ""
    lines = [
        "\n## Approved expectations and current execution checks",
        "For a PASS verdict, include one line per approved expectation: CHECK 1 [S1.C1,S1.C2]: <which observed result proves each clause>.",
        "For a FAIL verdict, include a CHECK line citing the failed check for the approved expectation it contradicts.",
        "Use the actual check IDs below. A check for a different action, position, value, or record cannot prove the requirement.",
        "If a step expects opening a particular row position, also cite its recorded open action (S#.A#).",
        "If an approved clause is missing or the script applied a different action, return a corrected script.",
    ]
    for n, expected in expectations.items():
        lines.append(f"Step {n} expects: {expected}")
        lines.extend(f"  {identifier}: {detail[:700]}" for identifier, detail in checks.get(n, []))
    return "\n".join(lines)


def _joined_checks(answer):
    """`CHECK 1 [S1.C1]:` followed by bullet or indented lines counts as one CHECK line."""
    out = []
    for line in answer.splitlines():
        if (out and re.fullmatch(r"CHECK \d+ \[[^\]]+\]:.*", out[-1]) and line.strip()
                and (line.lstrip().startswith(("-", "*", "•")) or line[:1].isspace())):
            out[-1] = out[-1].rstrip() + " " + line.strip().lstrip("-*• ").strip()
        else:
            out.append(line)
    return "\n".join(out)


_DEFAULT_CHECK = re.compile(r"(?:got\s+(?:0(?:\.0+)?|false|null|\"\"|''|\[\])|=\s*'?0(?:\.0+)?'?\s*✓|\(\s*(?:0(?:\.0+)?|false|)\s*\))$", re.I)


def _has_non_default_prestate(field, upto_step, checks):
    """True when an earlier check (or earlier check in the same step) observed `field` with a non-default value."""
    for step_n, items in sorted(checks.items()):
        if step_n > upto_step:
            continue
        limit = items[:-1] if step_n == upto_step else items
        for ident, detail in limit:
            if ident.startswith(f"S{step_n}.C") and field in detail and not _DEFAULT_CHECK.search(detail.strip()):
                return True
    return False


def validate(answer, status, expectations, checks, *, expected_fields=None, non_default_before=None):
    """Check coverage and citation ownership. The reviewing AI assesses semantic correspondence."""
    if not expectations or status == "BLOCKED":
        return {}, ""
    claims = {}
    fenced = False
    for line in _joined_checks(answer).splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if fenced or not line.startswith("CHECK "):
            continue
        claim = re.fullmatch(r"CHECK (\d+) \[([^\]]+)\]:\s*(\S.*)", line)
        if not claim:
            return {}, "Use CHECK <step> [<check IDs>]: <specific observation>."
        raw_step, citations, reason = claim.groups()
        n = int(raw_step)
        ids = [value.strip() for value in citations.split(",")]
        available = dict(checks.get(n, []))
        if n in claims or n not in expectations or any(identifier not in available for identifier in ids):
            return {}, "Each CHECK must cite checks from its own approved step in the current execution."
        if status == "PASS" and not any(identifier.startswith(f"S{n}.C") for identifier in ids):
            return {}, "Cite at least one actual screen check per step. Action screenshots can supplement it."
        if status == "PASS":
            opened_positions = {int(m.group(1)) for identifier in ids if identifier.startswith(f"S{n}.A")
                                if (m := re.match(r"Opened .+ row (\d+):", available[identifier]))}
            missing = _opened_row_positions(expectations[n]) - opened_positions
            if missing:
                return {}, (f"Step {n} has no cited open action for approved row position(s) "
                            f"{', '.join(map(str, sorted(missing)))}. Verify the actual position before reopening.")
            want_fields = (expected_fields or {}).get(n) or (expected_fields or {}).get(str(n)) or []
            cited_text = "\n".join(available[identifier] for identifier in ids if identifier.startswith(f"S{n}.C"))
            missing_fields = [f for f in want_fields if f not in cited_text]
            if missing_fields:
                return {}, (f"Step {n} PASS evidence does not cite any screen/raw-data check for approved field(s) "
                            f"{missing_fields}. Verify the exact field instead of substituting another.")
            need_pre = (non_default_before or {}).get(n) or (non_default_before or {}).get(str(n)) or []
            missing_pre = [f for f in need_pre if not _has_non_default_prestate(f, n, checks)]
            if missing_pre:
                return {}, (f"Step {n} checks {missing_pre} at a default value without proving a non-default pre-state "
                            f"before the action/cron (avoid 0 -> 0 tautology). Verify a non-default value first.")
        claims[n] = {"checks": ids, "reason": reason}
    if status == "PASS" and set(claims) != set(expectations):
        return {}, "Provide CHECK evidence for every approved expectation before PASS."
    if status == "FAIL" and not any(f"S{n}.FAIL" in claim["checks"] for n, claim in claims.items()):
        failed = next((n for n, items in checks.items() if any(key == f"S{n}.FAIL" for key, _ in items)), None)
        example = f" Use CHECK {failed} [S{failed}.FAIL]: <observed contradiction>." if failed is not None else ""
        return {}, "Cite the failed check that contradicts the approved expectation before FAIL." + example
    return claims, ""


def quoted_message_failure(result, expectations):
    """Confirm an explicit message mismatch from a captured refusal in the same step."""
    if result.get("verdict") != "FAIL" or result.get("probe_navigation"):
        return None
    step = next((s for s in result.get("steps", []) if s["status"] == "FAIL"), None)
    if step is None:
        return None
    number = step["n"]
    expected = expectations.get(number, "")
    match = re.search(r'(?i)(?:nội dung|thông báo|message)[^“"]{0,80}(?:“([^”]+)”|"([^"]+)")', expected)
    if not match:
        return None
    message = (match[1] or match[2]).strip()
    error = step.get("error", "")
    checks = {
        "o.expect_text": error == f"Text {message!r} is not visible",
        "o.expect_notification": error.startswith(f"No message containing {message!r}."),
    }
    calls = [call for call in result.get("commands", []) if call.get("step") == number]
    failed = calls[-1] if calls else {}
    if (failed.get("status") != "expectation_failed" or not checks.get(failed.get("name"))
            or not any(call.get("name") == "o.form.save" and call.get("status") == "ok" for call in calls[:-1])):
        return None
    refusals = [shot["caption"].removeprefix("Save refused: ").strip() for shot in step.get("evidence", [])
                if shot.get("ok") and shot.get("framed") and shot.get("caption", "").startswith("Save refused: ")]
    page = (result.get("inspection") or {}).get("page") or {}

    def normalize(text):
        return " ".join(text.casefold().split())

    want = normalize(message)
    visible = [text for key in ("dialogs", "notifications") for text in page.get(key, []) if text.strip()]
    if page.get("invalid") or any(want in normalize(text) for text in visible):
        return None
    observed = [text for text in visible if any(normalize(text).startswith(normalize(shot)) for shot in refusals)]
    # A different validation (for example, a missing required field) still needs repair.
    same_warning = [text for text in observed if any(
        SequenceMatcher(None, want, normalize(sentence).removeprefix("validation error ")).ratio() >= .75
        for sentence in re.split(r"(?<=[.!?])\s+", text))]
    if not same_warning:
        return None
    actual = " | ".join(same_warning)
    reason = f"Odoo refused to save. The visible message differs from the approved wording. Expected: {message!r}. Observed: {actual}"
    return number, reason
