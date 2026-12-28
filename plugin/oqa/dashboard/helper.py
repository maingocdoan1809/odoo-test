"""How a run asks the AI for help while it goes on: a request in the queue of the dashboard, for the agent that listens there."""
from . import inbox


def repair_params(sid, workspace, paused, headless, single, parallel=None) -> dict:
    """What the agent is told about a stuck case, and what is needed to start its run again when it ended meanwhile."""
    params = {"session": sid, "workspace": workspace, "case": paused.get("case"), "command": paused.get("command"), "headless": headless, "single": single}
    if paused.get("mode") == "drive":
        params["mode"] = "drive"
    if parallel:
        params["parallel"] = str(parallel)
    return params


def repairs(sid) -> list[dict]:
    """The requests about stuck cases of a session that nobody finished yet."""
    return [r for r in inbox.all_requests(50) if r["type"] == "repair" and r["params"].get("session") == sid and r["status"] in ("pending", "running")]


def reviews(sid, statuses=("pending", "running")) -> list[str]:
    """The cases that did not pass and that the agent is still looking over."""
    return [r["params"].get("case") for r in inbox.all_requests(200)
            if r["type"] == "review" and r["params"].get("session") == sid and r["status"] in statuses]


class Helper:
    """`wait`: the run stays open for the answers while an agent listens. An agent that runs `oqa run` in the foreground cannot answer it, so
    this is asked for with --wait-ai."""

    def __init__(self, sid, workspace, headless, single, parallel, wait):
        self.sid, self.workspace, self.headless, self.single, self.parallel, self.wait = sid, workspace, headless, single, parallel, wait

    def listening(self) -> bool:
        return inbox.agent_connected() or inbox.agent_busy(inbox.all_requests(50))

    def working_on(self, case_id) -> bool:
        return any(r["params"].get("case") == case_id and r["status"] == "running" for r in repairs(self.sid))

    def review(self, case_id):
        """A case did not pass: the agent looks at it now, while the other cases run."""
        if case_id not in reviews(self.sid, ("pending",)):     # one the agent works on may be about the attempt before
            inbox.create("review", {"session": self.sid, "workspace": self.workspace, "case": case_id, "cases": 1})

    def reviewing(self) -> list[str]:
        return reviews(self.sid)

    def ask(self, paused):
        if not any(r["params"].get("case") == paused["case"] for r in repairs(self.sid)):
            inbox.create("repair", repair_params(self.sid, self.workspace, paused, self.headless, self.single, self.parallel))
