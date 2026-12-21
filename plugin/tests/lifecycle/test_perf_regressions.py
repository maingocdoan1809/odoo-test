import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from oqa import OqaError, store
from oqa.odoo import rpc_transport
from oqa.odoo.rpc import Odoo, RpcError
from oqa.run import batch, judge
from oqa.ui import expect
from oqa.ui.data import Data
from oqa.ui.proof import Proof
from tests.lifecycle import test_judge as judge_cases


@pytest.fixture
def rpc_server():
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            server = self.server
            server.requests.append((self.path, self.client_address[1], self.headers["Cookie"], self.headers["Host"]))
            if self.path == server.drop_once:
                server.drop_once = None
                self.close_connection = True
                return
            if self.path.endswith("/authenticate"):
                data = {"uid": 7, "user_context": {}}
            elif self.path.endswith("/version_info"):
                data = {"server_version": "19.0", "server_version_info": [19, 0]}
            elif self.path.endswith("/fields_get"):
                data = {"name": {"type": "char"}}
            else:
                data = 1
            body = json.dumps({"result": data}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if self.path.endswith("/authenticate"):
                self.send_header("Set-Cookie", "session_id=fixture; Path=/")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.requests = []
        server.drop_once = None
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(timeout=3)


@contextmanager
def rpc_for(server):
    rpc = Odoo(f"http://localhost:{server.server_port}", "fixture")
    try:
        yield rpc.login("user", "fixture")
    finally:
        for handler in rpc.opener.handlers:
            if isinstance(handler, (rpc_transport.PersistentHTTP, rpc_transport.PersistentHTTPS)):
                handler._close()


def test_rpc_reuses_one_socket_with_original_host_and_session_cookie(rpc_server):
    with rpc_for(rpc_server) as rpc:
        assert rpc.fields("sale.order") == {"name": {"type": "char"}}
        assert rpc.server_version() == "19.0"
    assert len({request[1] for request in rpc_server.requests}) == 1
    assert [r[2] for r in rpc_server.requests] == [None, "session_id=fixture", "session_id=fixture", "session_id=fixture"]
    assert {r[3] for r in rpc_server.requests} == {f"localhost:{rpc_server.server_port}"}


def test_rpc_reconnects_stale_socket_and_only_replays_reads(rpc_server):
    with rpc_for(rpc_server) as rpc:
        read_path = "/web/dataset/call_kw/sale.order/fields_get"
        rpc_server.drop_once = read_path
        assert "name" in rpc.fields("sale.order")
        reads = [r for r in rpc_server.requests if r[0] == read_path]
        assert len(reads) == 2 and reads[0][1] != reads[1][1]
        assert all(r[2] == "session_id=fixture" for r in reads)

        write_path = "/web/dataset/call_kw/sale.order/create"
        rpc_server.drop_once = write_path
        with pytest.raises(RpcError, match="does not answer"):
            rpc.call("sale.order", "create", [{"name": "test"}], write=True)
        assert [r[0] for r in rpc_server.requests].count(write_path) == 1
        assert rpc.server_version() == "19.0"
        assert rpc_server.requests[-1][2] == "session_id=fixture"


def test_rpc_loopback_cache_is_per_port_and_remote_address_is_untouched(monkeypatch):
    monkeypatch.setattr(rpc_transport, "_loopback", {})
    dialed = []

    def dial(address, *_args):
        dialed.append(address)
        if address == ("127.0.0.1", 8069):
            raise ConnectionRefusedError()
        return object()

    monkeypatch.setattr(rpc_transport.socket, "create_connection", dial)
    rpc_transport._connect(("localhost", 8069), 1)
    rpc_transport._connect(("localhost", 8069), 1)
    rpc_transport._connect(("localhost", 8070), 1)
    rpc_transport._connect(("example.test", 8069), 1)
    assert dialed == [("127.0.0.1", 8069), ("::1", 8069), ("::1", 8069),
                      ("127.0.0.1", 8070), ("example.test", 8069)]


def test_expect_zero_records_checks_missing_pager_and_rows_without_waiting(monkeypatch):
    scope, view = object(), object()
    visible = Mock(side_effect=lambda selector, _scope, timeout: [view] if selector == expect.RECORD_VIEWS else [])
    o = SimpleNamespace(settle=Mock(), scope=lambda: scope, visible=visible, _check=Mock())
    sleep = Mock()
    monkeypatch.setattr(expect.time, "sleep", sleep)
    assert expect.Expects.expect_count(o, 0) == 0
    assert visible.call_count == 3
    assert all(call.kwargs["timeout"] == 0 for call in visible.call_args_list)
    assert o._check.call_args.kwargs == {"expected": 0}
    sleep.assert_not_called()


def test_generated_identifiers_are_sourced_only_in_the_case_that_created_them():
    o = Proof()
    data = Data(o, case="C1", run_id="20261219-123456")
    key = data.key("name")
    other = data.uniq("other")
    assert data.uniq("name") == key
    assert o.source_of([key, other]) == "data"
    assert o.source_of([key, "literal-42"]) == "literal"
    expected_case = {"analysis": {"steps": [{"n": 1}]}, "raw": {}}
    checks = [{"source": o.source_of(value), "items": [value]} for value in (key, other, "literal-42")]
    assert batch.unsourced_expected(expected_case, {"steps": [{"n": 1, "checks": checks}]}) == {1: ["literal-42"]}
    composite = f"{key} Đà Nẵng"
    invented = f"{key} 999999"
    comp_checks = [{"source": o.source_of(v), "items": [v]} for v in (composite, invented)]
    assert batch.unsourced_expected(expected_case, {"run_keys": [key], "steps": [{"n": 1, "checks": comp_checks}]}) == {
        1: [invented.replace(" ", "")]
    }
    Data(o, case="C2", run_id="20261219-123456")
    assert o.source_of(key) == "literal"


@pytest.mark.parametrize(("options", "mode"), [
    ({}, "off"), ({"judge": False}, "off"), ({"judge": True}, "all"),
    ({"judge_mode": "selective", "judge": False}, "selective"), ({"judge_mode": "off", "judge": True}, "off"),
    ({"judge_mode": "all"}, "all"),
])
def test_judge_mode_preserves_legacy_sessions_and_explicit_override(monkeypatch, options, mode):
    monkeypatch.setattr(judge.store, "session", lambda _sid: {"data": options})
    assert judge.mode("s") == mode
    assert judge.enabled("s") == (mode != "off")


@pytest.mark.parametrize(("verdict", "flagged", "pending"), [
    ("PASS", False, False), ("PASS", True, True), ("FAIL", False, True), ("BLOCKED", False, True),
])
def test_selective_judge_runs_only_for_risky_browser_results(tmp_path, monkeypatch, verdict, flagged, pending):
    class Live(judge_cases.FakeLive):
        def run(self, script):
            result = super().run(script)
            if flagged:
                result["free"] = ["fallback"]
            return result

    monkeypatch.setattr(judge_cases.FakeLive, "verdict", verdict)
    monkeypatch.setattr(batch, "Live", Live)
    report = Mock()
    monkeypatch.setattr(batch.report, "write", report)
    sid = judge_cases._session(tmp_path)
    store.update_session_data(sid, judge_mode="selective")
    store.update_case(sid, "C1", analysis={"profile": "admin", "steps": [{"n": 1}]})
    batch.run_session(sid, scripts=str(tmp_path), out=None)
    result = store.case(sid, "C1")["result"]
    assert ("C1" in judge.pending(sid)) is pending
    if pending:
        assert result["judge"]["state"] == "pending"
        assert store.session(sid)["phase"] == "RUN"
        report.assert_not_called()
        with pytest.raises(OqaError, match="closed in this session"):
            batch.settle_review(sid, "C1", "APPROVE")
    else:
        assert "judge" not in result
        assert store.session(sid)["phase"] == "DONE"
        report.assert_called_once_with(sid)
