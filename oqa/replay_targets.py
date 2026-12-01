"""Compile portable Odoo references into self-contained Playwright expressions."""
import json
import re

from .state import GateError


_STRING = r'"(?:[^"\\]|\\.)*"'
_TOKEN = re.compile(r"\$OQA_(ACTION|RECORD|LABEL|NAME)\(\s*(" + _STRING + r"(?:\s*,\s*" + _STRING + r")*)\s*\)")
_IDENTIFIER = re.compile(r"[A-Za-z_][\w.]*")
_FIELD = re.compile(r"[A-Za-z_]\w*")
PRECONDITION = "OQA_PRECONDITION: "


class Blocked(GateError):
    """The replay could not evaluate the business outcome."""


def status(error):
    return "BLOCKED" if isinstance(error, Blocked) or PRECONDITION in str(error) else "FAIL"


_RPC = """const rpc = async (path, params) => {
  let response, json;
  try {
    response = await page.request.post(path, {
      data: {jsonrpc: '2.0', method: 'call', params}, timeout: 8000
    });
    json = await response.json();
  } catch (error) {
    throw new Error('OQA_PRECONDITION: Odoo lookup failed at ' + path + ': ' + error.message.split('\\n')[0]);
  }
  if (!response.ok() || json?.error || !Object.hasOwn(json || {}, 'result')) {
    throw new Error('OQA_PRECONDITION: ' + (json?.error?.data?.message || json?.error?.message || 'Invalid response from ' + path));
  }
  return [json.result, response.url()];
};"""

_RECORD = """const find = async (model, field, value) => {
  const [rows] = await rpc('/web/dataset/call_kw/' + model + '/search_read', {
    model, method: 'search_read', args: [[[field, '=', value]]],
    kwargs: {fields: ['id', 'display_name'], limit: 2}
  });
  if (!Array.isArray(rows) || rows.length !== 1 || !Number.isInteger(rows[0].id)) {
    throw new Error('OQA_PRECONDITION: Expected one ' + model + ' where ' + field + ' equals ' + value + '; got ' + (rows?.length ?? 0));
  }
  return rows[0];
};"""


def action_token(xmlid):
    return f"$OQA_ACTION({json.dumps(xmlid)})"


def is_action_xmlid(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z_]\w*\.[\w.\-]+", value))


def _compile(match):
    kind, raw = match.groups()
    try:
        args = json.loads("[" + raw + "]")
    except ValueError as error:
        raise GateError("Invalid JSON string in an Odoo replay reference.") from error
    if kind == "NAME":
        if len(args) != 2 or not _IDENTIFIER.fullmatch(args[0]) or not args[1].strip():
            raise GateError("$OQA_NAME needs a model and an exact display name or code.")
        model, name = map(json.dumps, args)
        code = (
            f"const model = {model}, name = {name}; "
            "const [rows] = await rpc('/web/dataset/call_kw/' + model + '/name_search', "
            "{model, method: 'name_search', args: [], kwargs: {name, operator: '=', limit: 2}}); "
            "if (!Array.isArray(rows) || rows.length !== 1) "
            "throw new Error('OQA_PRECONDITION: Expected one ' + model + ' matching ' + name + '; got ' + (rows?.length ?? 0)); "
            "return rows[0][1];"
        )
        return _expression(code)
    record = args[1:] if kind == "ACTION" else args
    valid_record = (len(record) == 3 and _IDENTIFIER.fullmatch(record[0])
                    and _FIELD.fullmatch(record[1]) and record[2].strip())
    if kind == "ACTION":
        if not is_action_xmlid(args[0]) or (record and not valid_record):
            raise GateError('$OQA_ACTION needs an XML ID and optionally a model, field and value.')
        xmlid = json.dumps(args[0])
        model_or_empty = json.dumps(record[0] if record else "")
        result = (
            f"const [action, endpoint] = await rpc('/web/action/load', {{action_id: {xmlid}}}); "
            f"const model = {model_or_empty}; "
            "if (action?.type !== 'ir.actions.act_window' || !Number.isInteger(action.id) || (model && action.res_model !== model)) "
            f"throw new Error('OQA_PRECONDITION: Invalid window action ' + {xmlid}); "
            "const [version] = await rpc('/web/webclient/version_info', {}); "
        )
        if record:
            result += f"const id = (await find({', '.join(map(json.dumps, record))})).id; "
        else:
            result += (
                "if (action.res_model) await rpc('/web/dataset/call_kw/' + action.res_model + '/search_read', "
                "{model: action.res_model, method: 'search_read', args: [[]], kwargs: {fields: ['id'], limit: 1}}); "
                "const id = null; "
            )
        result += (
            "return await page.evaluate(({current, endpoint, version, actionId, id}) => { "
            "const currentPath = /^https?:/.test(current) ? new URL(current).pathname : ''; "
            "const routeRoot = currentPath.match(/^(.*?)(?:\\/action-\\d+)(?:\\/|$)/)?.[1] "
            "|| currentPath.match(/^(.*?\\/(?:odoo|system|web))(?:\\/|$)/)?.[1]; "
            "const modernRoot = (routeRoot || '/odoo').replace(/\\/web$/, '/odoo'); "
            "const legacyRoot = routeRoot?.endsWith('/web') ? routeRoot : '/web'; "
            "const major = String(version?.server_version_info?.[0] || version?.server_version || '').match(/\\d+/)?.[0]; "
            "if (!major) throw new Error('OQA_PRECONDITION: Could not determine the Odoo version'); "
            "const path = Number(major) >= 18 "
            "? modernRoot + '/action-' + actionId + (id ? '/' + id : '') "
            ": legacyRoot + '#action=' + actionId + (id ? '&id=' + id + '&view_type=form' : ''); "
            "return new URL(path, endpoint).href; }, {current: page.url(), endpoint, version, actionId: action.id, id});"
        )
    else:
        if not valid_record:
            raise GateError(f"$OQA_{kind} needs a model, technical field and exact value.")
        field = "id" if kind == "RECORD" else "display_name"
        result = f"return (await find({', '.join(map(json.dumps, record))})).{field};"
    return _expression(result, record)


def _expression(code, lookup=False):
    helpers = _RPC + (" " + _RECORD if lookup else "")
    return "(await (async () => { " + " ".join(helpers.split()) + " " + code + " })())"


def expand(code):
    expanded = _TOKEN.sub(_compile, code)
    if re.search(r"\$OQA_(?:ACTION|RECORD|LABEL|NAME)\(", expanded):
        raise GateError("Use double-quoted JSON strings in Odoo replay references.")
    return expanded


_LOCATOR = re.compile(r"(button|\.o_field_widget)\[name=['\"]([A-Za-z_]\w*)['\"]\]")


def observations(text, initial):
    """Only technical route and control hints. Record values and expected outcomes stay in the case."""
    known, routes, profile = {}, {}, initial
    for line in text.splitlines():
        role = re.match(r"//\s*profile:\s*(.+)", line.strip(), re.I)
        if role:
            profile = role[1].strip()
            continue
        if not line.lstrip().startswith("await page."):
            continue
        token = _TOKEN.search(line)
        if token and token[1] == "ACTION":
            xmlid, *record = json.loads("[" + token[2] + "]")
            routes[profile] = (xmlid, record[0] if record else "")
        elif line.lstrip().startswith("await page.goto("):
            routes.pop(profile, None)
        if profile not in routes:
            continue
        xmlid, model = routes[profile]
        item = known.setdefault((profile, xmlid), {"profile": profile, "xmlid": xmlid, "model": model, "controls": []})
        if model:
            item["model"] = model
        for element, name in _LOCATOR.findall(line.replace(r'\"', '"')):
            locator = f"{element}[name='{name}']"
            if locator not in item["controls"] and len(item["controls"]) < 8:
                item["controls"].append(locator)
    return list(known.values())[:15]
