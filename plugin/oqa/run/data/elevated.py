"""Requests with all rights, for models the test account may not write: a temporary server action carries them out as superuser.

It answers only to the user who made it, knows only the few methods below, and deletes only records with an external id of a test. The code is
the same for every run: what to do comes with each request.
"""
from ...errors import OqaError
from ...odoo import RpcError

NAME = "OQA test data (temporary)"
METHODS = ("search", "search_count", "search_read", "read", "fields_get", "load", "write", "unlink")
CODE = """
request = env.context.get("oqa_request")
if env.uid != %d or not request:
    raise UserError("This action only prepares test data for oqa")
name, method, args, more = request["model"], request["method"], request["args"], request["kwargs"]
records = env[name].sudo().with_context(request["context"])
if method == "search":
    result = records.search(*args, **more).ids
elif method == "search_count":
    result = records.search_count(*args, **more)
elif method == "search_read":
    result = records.search_read(*args, **more)
elif method == "fields_get":
    result = records.fields_get(*args, **more)
elif method == "read":
    result = records.browse(args[0]).read(*args[1:], **more)
elif method == "load":
    result = records.load(*args)
elif method == "write":
    result = records.browse(args[0]).write(args[1])
elif method == "unlink":
    marks = env["ir.model.data"].sudo()
    if name == "ir.model.data":
        ours = marks.search([("module", "=", "__oqa__"), ("id", "in", args[0])]).ids
    else:
        ours = marks.search([("module", "=", "__oqa__"), ("model", "=", name), ("res_id", "in", args[0])]).mapped("res_id")
    if set(args[0]) - set(ours):
        raise UserError("Only test data of oqa is deleted")
    result = records.browse(args[0]).unlink()
else:
    raise UserError("Unknown request")
action = {"oqa": result}
"""


def remove(plain, action):
    """Delete the action a run left behind. It may be gone already."""
    if plain.call("ir.actions.server", "search_count", [[["id", "=", action], ["name", "=", NAME]]]):
        plain.call("ir.actions.server", "unlink", [[action]], write=True)


class Elevated:
    """Stands in for the RPC client `plain` of the main account. `keep(id)` is told the action as soon as it is there."""

    def __init__(self, plain, why, keep):
        self.plain, self.uid, self.user_context, self.login_name, self._fields = plain, plain.uid, plain.user_context, plain.login_name, {}
        try:
            groups = "group_ids" if "group_ids" in plain.fields("ir.actions.server") else "groups_id"
            model = plain.search_read("ir.model", [["model", "=", "res.partner"]], ["model"], limit=1)[0]["id"]
            self.action = plain.call("ir.actions.server", "create", [{"name": NAME, "model_id": model, "state": "code", "code": CODE % plain.uid,
                                                                      groups: [[6, 0, [plain.xmlid("base.group_system")[1]]]]}], write=True)
        except (RpcError, IndexError) as error:
            raise OqaError(f"the account {plain.login_name} has no right to {why}, and may not make a server action that could (it needs the Settings right): {error}") from error
        keep(self.action)

    def call(self, model, method, args=None, kwargs=None, write=False, timeout=60):
        if method == "check_access_rights":
            return True
        more = dict(kwargs or {})
        request = {"model": model, "method": method, "args": args or [], "context": more.pop("context", self.user_context), "kwargs": more}
        return self.plain.call("ir.actions.server", "run", [[self.action]], {"context": {**self.user_context, "oqa_request": request}}, write=True, timeout=timeout)["oqa"]

    def fields(self, model):
        if model not in self._fields:
            self._fields[model] = self.call(model, "fields_get", [], {"attributes": ["type", "relation", "readonly", "depends"]})
        return self._fields[model]
