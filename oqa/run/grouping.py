"""Group cases by shared knowledge (model/screen/profile) and dependency, and manage persistent group queues."""
import re
from collections import defaultdict

_LANG_SWITCH_RE = re.compile(
    r"(?:đổi ngôn ngữ|chuyển ngôn ngữ|change language|switch language|set_lang|ja_jp|en_us|日本語|locale)",
    re.I,
)


def _case_text(c) -> str:
    raw = c.get("raw") or {}
    a = c.get("analysis") or {}
    parts = [raw.get("title", ""), raw.get("precondition", ""), raw.get("steps", ""), raw.get("expected", "")]
    for s in a.get("steps", []):
        parts.extend([s.get("action", ""), s.get("expected", "")])
    return " ".join(str(p) for p in parts if p)


def is_lang_switch_case(c) -> bool:
    return bool(_LANG_SWITCH_RE.search(_case_text(c)))


def _primary_key(c):
    a = c.get("analysis") or {}
    profile = a.get("profile") or "admin"
    models = sorted({m for m, _ in a.get("under_test", []) if m})
    screens = sorted({s for s in a.get("screens", []) if s})
    primary = models[0] if models else (screens[0] if screens else "general")
    return profile, primary


def _topo_sort(cases):
    """Order cases by `depends_on` inside a group while preserving original workbook order."""
    by_id = {c["id"]: c for c in cases}
    order = {c["id"]: i for i, c in enumerate(cases)}
    done, visiting, out = set(), set(), []

    def visit(cid):
        if cid in done or cid in visiting or cid not in by_id:
            return
        visiting.add(cid)
        deps = (by_id[cid].get("analysis") or {}).get("depends_on") or []
        for dep in deps:
            if dep in by_id:
                visit(dep)
        visiting.discard(cid)
        done.add(cid)
        out.append(by_id[cid])

    for c in sorted(cases, key=lambda x: order[x["id"]]):
        visit(c["id"])
    return out


def group_cases(cases, *, max_group_size=6):
    """Partition selected cases into knowledge-sharing groups + isolated language-switch groups.

    Each group is assigned to ONE persistent sub-agent that loads shared Sitemap + Knowledge + BD once
    and processes its queue sequentially.
    """
    lang_by_profile = defaultdict(list)
    normal_buckets = defaultdict(list)

    for c in cases:
        profile, primary = _primary_key(c)
        if is_lang_switch_case(c):
            lang_by_profile[profile].append(c)
        else:
            normal_buckets[(profile, primary)].append(c)

    groups = []
    idx = 0
    for (profile, primary), items in sorted(normal_buckets.items()):
        ordered = _topo_sort(items)
        for start in range(0, len(ordered), max_group_size):
            chunk = ordered[start:start + max_group_size]
            idx += 1
            models = sorted({m for c in chunk for m, _ in (c.get("analysis") or {}).get("under_test", []) if m})
            screens = sorted({s for c in chunk for s in (c.get("analysis") or {}).get("screens", []) if s})
            groups.append({
                "group_id": f"G{idx:02d}-{primary}",
                "profile": profile,
                "topic": primary,
                "models": models,
                "screens": screens,
                "exclusive": False,
                "cases": chunk,
            })

    # Language-switch cases run in exclusive sequential groups so they cannot corrupt parallel workers' UI language
    for profile, items in sorted(lang_by_profile.items()):
        idx += 1
        ordered = _topo_sort(items)
        models = sorted({m for c in ordered for m, _ in (c.get("analysis") or {}).get("under_test", []) if m})
        screens = sorted({s for c in ordered for s in (c.get("analysis") or {}).get("screens", []) if s})
        groups.append({
            "group_id": f"G{idx:02d}-lang-{profile}",
            "profile": profile,
            "topic": "language-switch",
            "models": models,
            "screens": screens,
            "exclusive": True,
            "cases": ordered,
        })
    return groups


class GroupQueue:
    """State machine for one persistent group sub-agent.

    A case is not done until AI review confirms PASS/FAIL (AWAITING_VERDICT gate).
    The sub-agent is not done until every case in its queue is finalized.
    """

    def __init__(self, group):
        self.group_id = group["group_id"]
        self.cases = list(group["cases"])
        self._ids = [c["id"] for c in self.cases]
        self._by_id = {c["id"]: c for c in self.cases}
        self.state = {cid: "QUEUED" for cid in self._ids}
        self.verdict = {}
        self.patch_request = {}
        self.active_case = None

    def next_case(self):
        """Return the current active case (if still awaiting/patching) or claim the next QUEUED case."""
        if self.active_case and self.state[self.active_case] in ("RUNNING", "PATCHING", "AWAITING_VERDICT"):
            return self._by_id[self.active_case]
        for cid in self._ids:
            if self.state[cid] == "QUEUED":
                self.active_case = cid
                self.state[cid] = "RUNNING"
                return self._by_id[cid]
        self.active_case = None
        return None

    def submit_for_review(self, cid, candidate_verdict):
        """Sub-agent finished running script: hold LiveProc & sub-agent open until AI Reviewer decides."""
        self.state[cid] = "AWAITING_VERDICT"
        self.verdict[cid] = {"candidate": candidate_verdict, "final": None}

    def confirm_verdict(self, cid, final_verdict):
        """AI Reviewer approved PASS/FAIL: finalize this case so the persistent worker can advance."""
        self.state[cid] = "DONE"
        self.verdict[cid] = {**(self.verdict.get(cid) or {}), "final": final_verdict}
        self.patch_request.pop(cid, None)
        if self.active_case == cid:
            self.active_case = None

    def reject_verdict(self, cid, reason, *, target_step=None, patch_mode="extend"):
        """AI Reviewer rejected (e.g. missing evidence): keep browser & sub-agent alive for in-place patch."""
        if patch_mode not in ("extend", "rewind", "rerun"):
            patch_mode = "extend"
        self.state[cid] = "PATCHING"
        self.active_case = cid
        self.patch_request[cid] = {"reason": reason, "target_step": target_step, "mode": patch_mode}
        return self.patch_request[cid]

    def is_done(self) -> bool:
        return all(self.state[cid] == "DONE" for cid in self._ids)

    def summary(self):
        return {
            "group_id": self.group_id,
            "active_case": self.active_case,
            "done": self.is_done(),
            "states": dict(self.state),
            "verdicts": dict(self.verdict),
        }
