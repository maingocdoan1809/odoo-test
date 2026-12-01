import json
import shutil
import subprocess

import pytest

from oqa import knowledge_flow, live, regression, replay_targets, replays
from oqa.state import GateError


@pytest.mark.parametrize(("version", "action", "record", "current", "suffix"), [
    (19, 70, 101, "/odoo", "/odoo/action-70/101"),
    (19, 186, 202, "/system/action-99/1", "/system/action-186/202"),
    (17, 93, 303, "/prefix/web", "/prefix/web#action=93&id=303&view_type=form"),
    (19, 70, None, "/odoo", "BLOCKED"),
])
def test_portable_action_resolves_record_on_the_target_server(version, action, record, current, suffix):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is needed for the portable replay expression")
    expression = replay_targets.expand('$OQA_ACTION("base.action_orders", "sale.order", "name", "New order")')
    source = """
import vm from "node:vm";
const endpoint = "https://target.invalid";
const page = {
  evaluate: (fn, arg) => vm.runInNewContext("(" + fn.toString() + ")(arg)", {URL, arg}),
  url: () => endpoint + CURRENT,
  request: { post: async (path, {data}) => {
    let result;
    if (path === "/web/action/load" && data.params.action_id === "base.action_orders") {
      result = {id: ACTION, type: "ir.actions.act_window", res_model: "sale.order"};
    } else if (path === "/web/webclient/version_info") {
      result = {server_version_info: [VERSION]};
    } else if (path === "/web/dataset/call_kw/sale.order/search_read" &&
              JSON.stringify(data.params.args) === JSON.stringify([[["name", "=", "New order"]]])) {
      result = RECORD ? [{id: RECORD}] : [];
    } else throw new Error("unexpected RPC");
    return {ok: () => true, url: () => endpoint + path, json: async () => ({result})};
  }}
};
try { console.log(await vm.runInNewContext("(async () => " + CODE + ")()", {page})); } catch (error) {
  if (!error.message.startsWith("OQA_PRECONDITION: Expected one sale.order")) throw error;
  console.log("BLOCKED");
}
""".replace("ACTION", str(action)).replace("VERSION", str(version)).replace("RECORD", json.dumps(record)).replace("CURRENT", json.dumps(current)).replace("CODE", json.dumps(expression))
    done = subprocess.run([node, "--input-type=module", "-"], input=source, text=True, capture_output=True, check=True)
    assert done.stdout.strip() == (suffix if suffix == "BLOCKED" else "https://target.invalid" + suffix)


def test_transition_wait_and_verified_technical_knowledge(session):
    code = '\n'.join([
        '// step 1', '// frame: .o_form_view', '// shows: Approved',
        '// check-target: yes',
        '// transition: await page.waitForFunction(() => document.querySelector(".state").textContent === "Approved");',
        'await page.goto($OQA_ACTION("oqa.request_action", "oqa.request", "name", "fixture secret"));',
        'await page.locator("button[name=\'action_approve\']").click();',
    ])
    (block,), problems = live.parse_script(code, [{"n": 1}])
    assert not problems
    assert live.replay_checks(block, 8000)[0] == block["transition"]
    routes = replay_targets.observations(code, "Manager")
    assert routes[0]["controls"] == ["button[name='action_approve']"]
    replays.record(session, "ORD-001", "BLOCKED", verified_routes=routes)
    assert not any("replay-verified" in line for line in knowledge_flow.materials(session))
    replays.record(session, "ORD-001", "PASS", verified_routes=routes)
    (fact,) = [line for line in knowledge_flow.materials(session) if "replay-verified" in line]
    assert all(word in fact for word in ("environment main", "Manager", "oqa.request_action", "action_approve"))
    assert "fixture secret" not in fact
    with pytest.raises(GateError, match="double-quoted"):
        replay_targets.expand("$OQA_ACTION('bad')")
    assert regression.summarize([{"replay": "PASS", "timing": {"total_s": 2, "setup_s": 1}},
                                 {"replay": "BLOCKED", "timing": {"total_s": 4}}]) == {
        "cases": 2, "first_pass": 1, "timed_cases": 2, "p50_s": 3, "p95_s": 4, "phase_totals_s": {"setup_s": 1},
    }
