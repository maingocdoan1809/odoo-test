"""Tool-enforced preparation gates: analysis, language alignment, and full sitemap reading before `oqa batch`."""
import re
from collections import Counter

from .. import OqaError, store
from ..odoo import meta, sitemap

DEFAULT_MAX_CHARS = 8000

_LANG_ALIAS = {
    "en": "en_US", "en_us": "en_US", "english": "en_US",
    "ja": "ja_JP", "ja_jp": "ja_JP", "jp": "ja_JP", "japanese": "ja_JP",
    "vi": "vi_VN", "vi_vn": "vi_VN", "vn": "vi_VN", "vietnamese": "vi_VN",
}
_KANA = re.compile(r"[\u3040-\u30ff]")
_VI_DIACRITICS = re.compile(r"[ăâđêôơưĂÂĐÊÔƠƯáàảãạéèẻẽẹíìỉĩịóòỏõọúùủũụýỳỷỹỵ]")
_EN_UI_CUES = re.compile(
    r"\b(?:Save|Discard|Archive|Unarchive|Delete|Duplicate|Group By|Filters|Favorites|"
    r"Subject|Status|Contact Name|Ticket Record Type|Ticket Type|Large Category|Details|Related|Log note)\b"
)


def normalize_lang(code):
    raw = str(code or "").strip()
    if not raw:
        return ""
    return _LANG_ALIAS.get(raw.lower(), raw)


def detect_testcase_lang(case):
    """Return the Odoo lang code the testcase checks (explicit analysis.lang first, else inferred from text)."""
    analysis = case.get("analysis") or {}
    explicit = normalize_lang(analysis.get("lang"))
    if explicit:
        return explicit
    raw = case.get("raw") or {}
    parts = [raw.get("title", ""), raw.get("precondition", ""), raw.get("steps", ""), raw.get("expected", "")]
    for step in analysis.get("steps") or []:
        parts.extend([step.get("action", ""), step.get("expected", "")])
    text = " ".join(str(p) for p in parts if p)
    if len(_KANA.findall(text)) >= 3:
        return "ja_JP"
    if len(_EN_UI_CUES.findall(text)) >= 2:
        return "en_US"
    if _VI_DIACRITICS.search(text):
        return "vi_VN"
    if text.strip():
        return "en_US"
    return ""


def _target_cases(sid, ids=None):
    return [c for c in store.cases(sid) if c["selected"] and (not ids or c["id"] in ids)]


def session_screens(sid, ids=None):
    """Ordered unique action XML IDs declared in analysis.screens of the target cases."""
    screens = []
    for c in _target_cases(sid, ids):
        for xmlid in (c.get("analysis") or {}).get("screens") or []:
            if xmlid and xmlid not in screens:
                screens.append(xmlid)
    return screens


def lang_status(sid, rpc, ids=None):
    """Compare the profile's live Odoo language with the UI language checked by the session's testcases."""
    sess = store.session(sid)
    profile = (sess.get("data") or {}).get("profile") or "admin"
    live_lang = normalize_lang((getattr(rpc, "user_context", None) or {}).get("lang"))
    try:
        rows = rpc.call("res.lang", "search_read", [[["active", "=", True]]], {"fields": ["code", "name"]})
        available = [r["code"] for r in rows if r.get("code")]
    except Exception:                                            # noqa: BLE001
        available = [live_lang] if live_lang else []
    cases_lang = {c["id"]: detect_testcase_lang(c) for c in _target_cases(sid, ids)}
    counts = Counter(lang for lang in cases_lang.values() if lang)
    target_lang = counts.most_common(1)[0][0] if counts else ""
    mismatch = bool(target_lang and live_lang and target_lang != live_lang)
    return {
        "profile": profile,
        "live_lang": live_lang,
        "target_lang": target_lang,
        "mismatch": mismatch,
        "available_langs": available,
        "cases": cases_lang,
    }


def check_and_sync_lang(sid, rpc, *, sync=False, target_lang=None, accept=False, ids=None):
    """Record language check for `sid`, optionally switching the Odoo profile's user language to match."""
    status = lang_status(sid, rpc, ids=ids)
    desired = normalize_lang(target_lang) or status["target_lang"]
    switched_from = ""
    if (sync or target_lang) and desired and desired != status["live_lang"]:
        if status["available_langs"] and desired not in status["available_langs"]:
            raise OqaError(f"Language {desired!r} is not active in Odoo. Active: {', '.join(status['available_langs'])}")
        switched_from = status["live_lang"]
        rpc.call("res.users", "write", [[rpc.uid], {"lang": desired}], write=True)       # the tool's own setup step: the guard of Rpc.call allows it only with write=True
        if isinstance(getattr(rpc, "user_context", None), dict):
            rpc.user_context["lang"] = desired
        status["live_lang"] = desired
        status["target_lang"] = desired
        status["mismatch"] = False
        status["switched_from"] = switched_from
    elif accept:
        status["accepted"] = True

    store.event(sid, "lang_checked", data={
        "live_lang": status["live_lang"],
        "target_lang": desired,
        "mismatch": status["mismatch"],
        "accepted": bool(accept),
        "switched_from": switched_from,
    })
    return status


def chunk_text(text, max_chars=DEFAULT_MAX_CHARS):
    """Split text on line boundaries into parts of at most `max_chars` characters. Returns [(part, total, body), ...]."""
    limit = max(500, int(max_chars or DEFAULT_MAX_CHARS))
    lines = (text or "").splitlines()
    chunks, current, size = [], [], 0
    for line in lines:
        add_len = len(line) + (1 if current else 0)
        if current and size + add_len > limit:
            chunks.append("\n".join(current))
            current, size = [line], len(line)
        else:
            current.append(line)
            size += add_len
    if current or not chunks:
        chunks.append("\n".join(current))
    total = len(chunks)
    return [(idx, total, body) for idx, body in enumerate(chunks, 1)]


def _read_parts_by_screen(sid, *, lang=""):
    """Return {xmlid: {"parts": set[int], "total": int}} from recorded sitemap_read events."""
    seen = {}
    for ev in store.events(sid):
        if ev.get("kind") != "sitemap_read":
            continue
        data = ev.get("data") or {}
        if lang and data.get("lang") and data.get("lang") != lang:
            continue
        xmlid = data.get("screen")
        part, total = data.get("part"), data.get("total")
        if not xmlid or not isinstance(part, int) or not isinstance(total, int) or total < 1:
            continue
        slot = seen.setdefault(xmlid, {"parts": set(), "total": total})
        if slot["total"] != total:
            slot["parts"] = set()
            slot["total"] = total
        slot["parts"].add(part)
    return seen


def unread_sitemap(sid, *, lang="", ids=None):
    """Return {xmlid: {"read": [...], "total": int|None, "missing": [...]}} for screens not fully read."""
    screens = session_screens(sid, ids=ids)
    seen = _read_parts_by_screen(sid, lang=lang)
    pending = {}
    for xmlid in screens:
        slot = seen.get(xmlid)
        if not slot:
            pending[xmlid] = {"read": [], "total": None, "missing": [1]}
            continue
        missing = [p for p in range(1, slot["total"] + 1) if p not in slot["parts"]]
        if missing:
            pending[xmlid] = {"read": sorted(slot["parts"]), "total": slot["total"], "missing": missing}
    return pending


def read_sitemap(sid, rpc, *, screen=None, part=None, max_chars=DEFAULT_MAX_CHARS, ids=None):
    """Deliver one chunk of a screen's full sitemap in live language and record progress for the gate."""
    sess = store.session(sid)
    if not sess:
        raise OqaError(f"No session {sid}")
    screens = session_screens(sid, ids=ids)
    if not screens:
        raise OqaError(f"No screens found in analysis for session {sid}. Run `oqa session import-analysis` first.")
    profile = (sess.get("data") or {}).get("profile") or "admin"
    lang = normalize_lang((getattr(rpc, "user_context", None) or {}).get("lang"))
    pending = unread_sitemap(sid, lang=lang, ids=ids)

    xmlid = screen
    if not xmlid:
        if not pending:
            return {"complete": True, "lang": lang, "screens": screens,
                    "text": f"ALL SITEMAP PARTS COMPLETE for session {sid} (lang={lang or 'default'}): {', '.join(screens)}"}
        xmlid = next(s for s in screens if s in pending)
    if part is None:
        missing = (pending.get(xmlid) or {}).get("missing") or [1]
        part = missing[0]

    scr = sitemap.screen(rpc, sess["ws"], profile, xmlid)
    full_text = meta.describe(scr, full=True)
    parts = chunk_text(full_text, max_chars=max_chars)
    total = len(parts)
    if part < 1 or part > total:
        raise OqaError(f"Invalid --part {part} for {xmlid}: valid range is 1..{total}.")
    body = parts[part - 1][2]
    store.event(sid, "sitemap_read", data={"screen": xmlid, "part": part, "total": total, "lang": lang})

    after = unread_sitemap(sid, lang=lang, ids=ids)
    if xmlid in after:
        nxt = after[xmlid]["missing"][0]
        footer = (f"\n[Part {part}/{total} of {xmlid} (lang={lang or 'default'}) — INCOMPLETE. "
                  f"Run: oqa session sitemap --session {sid} --screen {xmlid} --part {nxt}]")
    elif after:
        nxt_screen = next(iter(after))
        footer = (f"\n[Part {part}/{total} of {xmlid} — COMPLETE. "
                  f"Next unread screen: oqa session sitemap --session {sid} --screen {nxt_screen} --part 1]")
    else:
        footer = f"\n[Part {part}/{total} of {xmlid} — ALL SITEMAP SCREENS COMPLETE (lang={lang or 'default'})]"

    return {
        "complete": not after,
        "screen": xmlid,
        "part": part,
        "total": total,
        "lang": lang,
        "unread": after,
        "text": body + footer,
    }


def _latest_lang_check(sid):
    latest = None
    for ev in store.events(sid):
        if ev.get("kind") == "lang_checked":
            latest = ev.get("data") or {}
    return latest


def lang_block(sid, case, rpc):
    """Why a case must not run now: the profile's language, read from Odoo at this moment, is not the one the case checks.
    The gate in `require_ready` trusts the event of an earlier `env-check`; a language changed since then (by a person, or by a
    run that restored it) would turn every label check of the case into a FAIL that is not a product defect. Empty when it is fine,
    when the user accepted the mismatch, or when Odoo cannot be asked."""
    target = detect_testcase_lang(case)
    ev = _latest_lang_check(sid) or {}
    if rpc is None or not target or (ev.get("accepted") and ev.get("mismatch")):
        return ""
    try:
        live = normalize_lang(rpc.call("res.users", "read", [[rpc.uid]], {"fields": ["lang"]})[0].get("lang"))
    except Exception:                                            # noqa: BLE001 - not being able to ask is not a reason to block
        return ""
    if live and live != target:
        return (f"The profile's Odoo language is {live!r} now, but this case checks a {target!r} screen: its label checks would fail "
                f"without any product defect. Run `oqa session env-check --session {sid} --sync-lang`, then run the case again.")
    return ""


def require_ready(sid, *, rpc=None, ids=None):
    """Hard gate before `oqa batch` / `oqa session run`: analysis + language alignment + full sitemap reading."""
    cases = _target_cases(sid, ids=ids)
    missing_analysis = [c["id"] for c in cases if not (c.get("analysis") or {}).get("steps")]
    if missing_analysis:
        raise OqaError(
            f"Gate blocked (analysis): cases without imported analysis: {', '.join(missing_analysis)}. "
            f"Run `oqa session import-analysis --session {sid} answer.json` first."
        )

    from . import readiness
    readiness.require(sid, ids)                      # profiles, PgAdmin, clock: nothing runs while one is missing, unless the user waived it

    lang_ev = _latest_lang_check(sid)
    if not lang_ev:
        raise OqaError(
            f"Gate blocked (language/env-check): run `oqa session env-check --session {sid}` before running `oqa batch`."
        )
    if lang_ev.get("mismatch") and not lang_ev.get("accepted"):
        raise OqaError(
            f"Gate blocked (language mismatch): testcase expects {lang_ev.get('target_lang')!r} "
            f"but profile is in {lang_ev.get('live_lang')!r}. "
            f"Run `oqa session env-check --session {sid} --sync-lang` to switch Odoo language "
            f"(or `--accept-lang` to keep {lang_ev.get('live_lang')!r})."
        )
    checked_lang = normalize_lang(lang_ev.get("live_lang"))
    if rpc is not None:
        live_lang = normalize_lang((getattr(rpc, "user_context", None) or {}).get("lang"))
        if checked_lang and live_lang and live_lang != checked_lang:
            raise OqaError(
                f"Gate blocked (language changed): env-check ran with {checked_lang!r} but profile is now {live_lang!r}. "
                f"Re-run `oqa session env-check --session {sid}`."
            )

    unread = unread_sitemap(sid, lang=checked_lang, ids=ids)
    if unread:
        first_screen = next(iter(unread))
        first_part = unread[first_screen]["missing"][0]
        detail = "; ".join(f"{xmlid} (missing parts {info['missing']})" for xmlid, info in unread.items())
        raise OqaError(
            f"Gate blocked (sitemap): read the full sitemap for every screen before running `oqa batch`. "
            f"Unread: {detail}. Run: `oqa session sitemap --session {sid} --screen {first_screen} --part {first_part}`."
        )
