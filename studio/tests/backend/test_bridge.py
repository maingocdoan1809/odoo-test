import json
import subprocess
import sys

import pytest

from oqa import OqaError
from oqa_studio.bridge.broker import scoped_server
from oqa_studio.bridge.oqa_tools import build_tools, script_file
from oqa_studio.bridge.scripts import ScriptRejected, check_script


VALID = 'def test(o, data):\n    with o.step(1, "Open"):\n        o.expect_visible(view="form")\n'


@pytest.mark.parametrize("source", [
    "import os\n" + VALID,
    "def test(o, data):\n    o.page.goto('https://invalid.test')\n",
    "def test(o, data):\n    data.create('sale.order')\n",
    "def test(o, data):\n    o.__class__()\n",
    "def test(o, data):\n    o.rpc = 0\n",
    "def test(o, data):\n    fn = open\n    fn('file')\n",
    "def test(o, data, other=0):\n    pass\n",
])
def test_ast_excludes_broad_python_and_direct_rpc_writes(source):
    with pytest.raises(ScriptRejected):
        check_script(source)


def test_ast_accepts_oqa_and_approved_setup_calls():
    check_script(VALID)
    check_script('def test(o, data):\n    with o.setup():\n        data.create("sale.order", "draft")\n    with o.step(1, "Open"):\n        o.open("sale.action_orders", record=data.ref("draft"))\n')


def test_windows_paths_are_scoped(tmp_path):
    assert script_file(tmp_path, "Sales!TC-01") == tmp_path / "Sales!TC-01.py"
    for invalid in ("../outside", "..\\outside", "CON", "test:stream"):
        with pytest.raises(OqaError):
            script_file(tmp_path, invalid)


def test_bridge_lists_only_phase_tools_and_validates_before_writing(tmp_path):
    gateway = object()
    session = {"id": "s1", "revision": 1, "oqa_session_id": "native"}
    analyse = build_tools("ANALYZE", session, gateway, tmp_path)
    assert analyse.dispatch("tools/call", {"name": "write_script", "arguments": {}})["isError"]
    prepare = build_tools("PREPARE", session, gateway, tmp_path, selected={"C1"}, guard=lambda: None)
    assert prepare.dispatch("tools/call", {"name": "write_script", "arguments": {"case_id": "C2", "source": VALID}})["isError"]
    assert not (tmp_path / "C2.py").exists()
    result = prepare.dispatch("tools/call", {"name": "write_script", "arguments": {"case_id": "C1", "source": VALID}})
    assert not result.get("isError") and (tmp_path / "C1.py").read_text() == VALID


def test_mcp_stdio_relay_lists_tools_through_loopback(tmp_path):
    import os

    session = {"id": "s1", "revision": 1, "oqa_session_id": "native"}
    registry = build_tools("ANALYZE", session, object(), tmp_path)
    messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}]
    with scoped_server(registry) as relay:
        cli = subprocess.run([sys.executable, *relay.args], input="\n".join(map(json.dumps, messages)) + "\n",
                             capture_output=True, text=True, env={**os.environ, **relay.env}, timeout=10, check=True)
    init, tools = map(json.loads, cli.stdout.splitlines())
    assert init["result"]["serverInfo"]["name"] == "oqa-studio"
    assert {tool["name"] for tool in tools["result"]["tools"]} == {"analysis_prompt", "read_cases", "read_sitemap", "dump_workbook", "read_layout"}
