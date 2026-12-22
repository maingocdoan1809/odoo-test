"""What the agent should know about the dashboard, one line per event, for a background monitor.

Two loops, so nothing depends on catching a single moment:
- every second: a request the user just made;
- every minute: the whole state again, compared with what was already said. It finds what was missed and what is stuck.
Silence means nothing changed: the agent is not woken, so waiting costs nothing.
"""
import time

from . import inbox

REMIND = 60          # a request nobody took
STUCK = 180          # a request that was taken, without a note since
NO_RESULT = 600      # a run without a new result
ACTIVE = ("pending", "running")


def describe(request):
    params = request["params"]
    about = [params.get(key) for key in ("workspace", "session", "case", "name") if params.get(key)]
    return f"{request['id']} {request['type']}" + (f" ({', '.join(map(str, about))})" if about else "")


class Watch:
    def __init__(self, overview, clock=time.time):
        self.overview, self.clock = overview, clock      # overview() is the dashboard's own state, or None when it does not answer
        self.said, self.sessions, self.down = {}, {}, False

    def _again(self, key, every):
        """True the first time for `key`, then once every `every` seconds."""
        now = self.clock()
        if now - self.said.get(key, float("-inf")) < every:
            return False
        self.said[key] = now
        return True

    def requests(self):
        """Requests waiting to be taken. While another one is being worked on a waiting one is told once, not repeated."""
        inbox.beat()
        rows = inbox.all_requests(50)
        busy = any(r["status"] == "running" for r in rows)
        lines = []
        for request in sorted((r for r in rows if r["status"] == "pending"), key=lambda r: r["created"]):
            key = ("pending", request["id"])
            first = key not in self.said
            if (first or not busy) and self._again(key, REMIND):
                lines.append(f"{'NEW' if first else 'STILL WAITING'} {describe(request)}. Take it: oqa dashboard next")
        return lines

    def state(self):
        """Compare everything with what was already said."""
        now, data = self.clock(), self.overview()
        if data is None:
            was, self.down = self.down, True
            return [] if was else ["DASHBOARD DOWN. The page does not answer. Start it: oqa dashboard --no-browser"]
        lines = ["DASHBOARD BACK"] if self.down else []
        self.down = False
        for request in data["requests"]:
            quiet = now - request["updated"]
            if request["status"] == "running" and quiet > STUCK and self._again(("stuck", request["id"]), STUCK):
                lines.append(f"STUCK {describe(request)}: taken, nothing reported for {int(quiet // 60)} min. Continue it, or finish it with done/fail")
        for session in (s for w in data["workspaces"] for s in w["sessions"]):
            lines += self._session(session, [r for r in data["requests"] if r["params"].get("session") == session["id"]], now)
        return lines

    def _session(self, session, requests, now):
        sid, phase, results = session["id"], session["phase"], sum(session["counts"].values())
        before, self.sessions[sid] = self.sessions.get(sid), {"phase": phase, "results": results, "since": now}
        changed = before is not None and before["phase"] != phase
        if before and not changed and before["results"] == results:
            self.sessions[sid]["since"] = before["since"]
        lines = []
        if changed:
            counts = ", ".join(f"{count} {name}" for name, count in session["counts"].items() if count) or "no result"
            lines.append(f"SESSION {sid}: {before['phase']} -> {phase} ({counts})")
        waits = any(r["status"] in ACTIVE for r in requests)
        # A pause asks the agent through a request. One that was answered, or never made, leaves the case waiting for nobody.
        answered = bool(requests) and max(requests, key=lambda r: r["created"])["status"] == "done"
        if phase == "paused" and not waits and (changed or answered) and self._again(("paused", sid, results), float("inf")):
            lines.append(f"STUCK {sid}: paused with no request for the agent. Look: oqa session show {sid}")
        quiet = now - self.sessions[sid]["since"]
        if phase == "running" and not waits and quiet > NO_RESULT and self._again(("quiet", sid), NO_RESULT):
            lines.append(f"STUCK {sid}: running, no new result for {int(quiet // 60)} min. Look: oqa session show {sid}")
        return lines


def follow(overview, every=60, say=print, sleep=time.sleep, turns=None):
    """Run until stopped (`turns` seconds in tests)."""
    watch, turn = Watch(overview), 0
    while turns is None or turn < turns:
        if inbox.other_agent():
            say("LISTENING ELSEWHERE. Another agent took over the dashboard. Do not listen again unless the user asks")
            return
        lines = watch.requests() + (watch.state() if turn % every == 0 else [])
        for line in lines:
            say(line)
        sleep(1)
        turn += 1
