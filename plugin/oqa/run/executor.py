"""Send recipe commands to the browser daemon and translate its answer into what the engine understands."""
import re

from ..browser import client
from ..errors import OqaError
from ..ui.errors import norm

FINDING = re.compile(r"is not visible|visible \w+ match|No unique|Expected one|Found \d+ |not found|no such|has no |cannot find", re.I)
CHANGES_DATA = {"save", "click", "dialog.confirm", "dialog.click", "action-menu", "favorite.save", "favorite.delete", "press"}
REFUSED = "refused by Odoo"


def typed_args(sent):
    """The arguments of a logged command as they were written: without the `op` key that splits `expect.text` into verb and leaf."""
    return {k: v for k, v in sent.items() if k != "op"} if isinstance(sent, dict) else sent


def translate(op, reply):
    """The engine status of a dispatcher envelope (exit 0 ok, 1 assertion failed, 2 tool error)."""
    message = reply.get("message") or ""
    if reply["exit_code"] == 0:
        return {"status": "ok", "actual": reply.get("actual"), "value": reply.get("data")}
    if reply["exit_code"] == 1:
        return {"status": "mismatch", "actual": reply.get("actual"), "message": message}
    if REFUSED in message:
        return {"status": "refused", "message": message}
    if reply.get("code") in ("BLOCKED", "USAGE"):
        return {"status": "blocked", "message": message}
    if reply.get("code") == "WRITE_OUTCOME_UNKNOWN" or (op in CHANGES_DATA and not FINDING.search(message)):
        return {"status": "unknown", "message": message}
    return {"status": "locator", "message": message}


class DaemonExecutor:
    def __init__(self, name, session_dir):
        self.name, self.session_dir, self.case = name, session_dir, ""

    def perform(self, command):
        op, args = command["op"], command["args"]
        verb, _, leaf = op.partition(".")
        sent = {**args, "op": leaf} if leaf else args
        meta = {"case": self.case, "command": command["id"], "step": command["step"]}
        try:
            reply = client.call(self.name, "do", {"command": verb, "args": sent, "op": op, "meta": meta}, timeout=180)
        except (OqaError, OSError) as error:
            return {"status": "unknown" if op in CHANGES_DATA else "blocked", "message": f"the browser did not answer: {error}"}
        shot = self.inside(reply["picture"]) if reply.get("picture") else ""
        return {**translate(op, reply), **({"shot": shot} if shot else {})}

    def reset(self):
        client.call(self.name, "reset", timeout=60)

    def button_context(self, op, before, after):
        try:
            return client.call(self.name, "button_context", {"op": op, "before": before, "after": after}, timeout=5)
        except (OqaError, OSError):
            return None  # Missing screen information always means using the original recipe.

    def snapshot(self, name, full=False):
        try:
            path = client.call(self.name, "capture", {"name": name, "full": full})["path"]
        except (OqaError, OSError):
            return ""
        return self.inside(path)

    def inside(self, path):
        """The path as results store it: relative to the session folder."""
        return str(path).replace(str(self.session_dir) + "/", "").replace(str(self.session_dir) + "\\", "")

    def controls(self):
        try:
            reply = client.call(self.name, "do", {"command": "snapshot", "args": {"limit": 60}, "meta": {"case": self.case, "command": "snapshot"}})
            found = (reply.get("data") or {}).get("controls") or []
        except (OqaError, OSError):
            return []
        return [{k: norm(v) for k, v in c.items() if k in ("ref", "name", "label", "text", "role", "field", "tag") and v} for c in found]
