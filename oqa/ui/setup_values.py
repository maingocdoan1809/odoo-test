"""Setup values are checked against the model before Odoo stores them (Odoo's Form refuses unknown fields up front).

Session 20261205-085906-78b0: `detailed_type` (an Odoo 17 field) on Odoo 19 and a company name passed to `partner_id`
reached Odoo and came back as raw database errors, which the agent then retried as UI problems.
"""
from ..odoo.access import similar
from ..odoo.rpc import RpcError
from .errors import ScriptError

RELATIONAL = {"many2one", "many2one_reference"}


def check_values(rpc, op, model, vals):
    """ScriptError for a field the model lacks or a many2one given something other than an id."""
    try:
        fields = rpc.fields(model)
    except Exception:
        return
    if not isinstance(fields, dict) or not fields:
        return
    for name, value in vals.items():
        info = fields.get(name)
        if info is None:
            close = similar(rpc, model, name)
            raise ScriptError(f"data.{op}({model!r}): {model} has no field {name!r} on this Odoo."
                              + (f" Close fields: {', '.join(close)}." if close else "") + " Repair the setup values.")
        if info.get("type") in RELATIONAL and value not in (False, None) and (isinstance(value, bool) or not isinstance(value, int)):
            raise ScriptError(f"data.{op}({model!r}): {name} links to {info.get('relation')} and needs a record id, got {value!r}. "
                              f"Use data.ref(key) for a setup record or data.pick({info.get('relation')!r}, domain, relation_id=True).")


def refused(call, op, model):
    """Run an RPC write; a refusal of the values is a script problem with Odoo's own message."""
    try:
        return call()
    except RpcError as error:
        text = str(error)
        if "AccessError" in text or "not allowed" in text.casefold():
            raise
        raise ScriptError(f"Odoo refused the setup data.{op}({model!r}): {text[:400]} Repair the setup values.") from error
