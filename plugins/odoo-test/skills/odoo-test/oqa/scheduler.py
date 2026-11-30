"""Which executor gets which ready case. Pure functions: no I/O, no clock, so the same inputs always give the same answer and the tests can replay a real session.

A worker that finished a case is kept for the next one: it already knows the screens, so a related case costs it far fewer tokens than a new agent would. A case goes to the idle
worker with the highest affinity; a new worker is created only when none can take it and a slot is free. A worker retires after 'life' cases (its context grows with each one).
"""
import os

from .store import read_json

DEFAULT_LIFE = 6
LOOKAHEAD = 1        # plans kept ready beyond the worker slots: the planner stays this many cases ahead of the executors, never further


def settings_file():
    from .paths import home

    return home() / "settings.json"


def life():
    """Cases one executor may take in a row: $OQA_AGENT_CASES, else agent_cases of <home>/settings.json, else DEFAULT_LIFE (1 to 50)."""
    raw = os.environ.get("OQA_AGENT_CASES", "").strip() or str((read_json(settings_file(), {}) or {}).get("agent_cases", "")).strip()
    try:
        return min(50, max(1, int(raw)))
    except ValueError:
        return DEFAULT_LIFE


def bucket(raw):
    """A difficulty score (steps + 2 x data to create + edge cases + heavy words) as 1..5."""
    return 1 if raw <= 4 else 2 if raw <= 7 else 3 if raw <= 10 else 4 if raw <= 14 else 5


def profile_of(case_id, item, plan, difficulty):
    """What the scheduler knows about a case: screens, module, role, difficulty (the planner's group_hint, else what the analysis says)."""
    hint = (plan or {}).get("group_hint") or {}
    screens = {str(s).strip().lower() for s in hint.get("screens") or [] if str(s).strip()}
    value = hint.get("difficulty")
    level = value if isinstance(value, int) and 1 <= value <= 5 else bucket(difficulty)
    return {"id": case_id, "screens": screens, "module": str(hint.get("module") or "").strip().lower(),
            "profile": str(hint.get("profile") or item.get("profile") or "").strip().lower(),
            "difficulty": level, "parents": set(item.get("depends_on") or [])}


def affinity(case, history):
    """How well the case fits a worker that already did the cases in history (their profiles, oldest first). Returns (score, reasons)."""
    score, why = 0.0, []
    if history:
        if any(case["screens"] & other["screens"] for other in history):
            score += 3
            why.append("same screen +3")
        if case["module"] and any(case["module"] == other["module"] for other in history):
            score += 2
            why.append("same module +2")
        if case["profile"] and any(case["profile"] == other["profile"] for other in history):
            score += 1
            why.append("same role +1")
        if any(other["id"] in case["parents"] for other in history):
            score += 5
            why.append("its prerequisite ran on this worker +5")
        gap = abs(history[-1]["difficulty"] - case["difficulty"]) * 0.5
        if gap:
            score -= gap
            why.append(f"difficulty gap -{gap:g}")
    return score, why or ["no common ground"]


def choose(ready, workers, busy, cap, limit, avoid=None):
    """Assign ready cases to workers.

    ready   [(case_id, profile)] in the order they should start
    workers [(worker_id, [profile of each case it did])] idle and alive, in the order they became idle
    busy    executors working now; cap the most at once; limit cases per worker
    avoid   {case_id: {worker_id}} workers that must not take that case (a rerun wants a fresh pair of eyes)
    Returns [(case_id, worker_id or None for a new worker, reason)]."""
    avoid = avoid or {}
    pool = {name: history for name, history in workers if len(history) < limit}
    out = []
    for case_id, profile in ready:
        if busy + len(out) >= cap:
            break
        best, best_score, best_why = None, None, []
        for name, history in pool.items():
            if name in avoid.get(case_id, ()):
                continue
            score, why = affinity(profile, history)
            if best_score is None or score > best_score:
                best, best_score, best_why = name, score, why
        if best is not None:
            pool.pop(best)
            out.append((case_id, best, f"{best} is idle and has done related work: {', '.join(best_why)} (score {best_score:g})"))
        else:
            out.append((case_id, None, "no idle worker can take it: a new worker"))
    return out


def retire(workers, limit, work_left):
    """Idle workers that should get no more cases: full (limit reached) or nothing is left to give."""
    return [name for name, history in workers if len(history) >= limit or not work_left]
