import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import claude_agent_sdk as claude
import pytest
from acp.schema import PermissionOption, ToolCallUpdate

from oqa_studio.agents import accounts, adapters, claude_catalog
from oqa_studio.agents.agy_sdk import AgyClient
from oqa_studio.agents.codex_sdk import _deny_approval
from oqa_studio.agents.transport import AgentError, Profile


@pytest.mark.parametrize("conversation", ["saved", "wrong"])
def test_claude_sdk_streams_and_pins_the_resumed_conversation(monkeypatch, tmp_path, conversation):
    events, ids = [], []
    monkeypatch.setattr(claude_catalog, "launch_spec", lambda *_: (["claude.exe"], {"CLAUDE_CONFIG_DIR": "scope"}))

    class Client:
        def __init__(self, *, options):
            assert options.resume == "saved"
            assert (options.model, options.effort) == ("sonnet", "medium")
            assert options.tools == [] and options.strict_mcp_config
            assert isinstance(options.mcp_servers, Path)
            servers = json.loads(options.mcp_servers.read_text())["mcpServers"]
            assert servers == {"oqa_studio": {"command": "bridge", "args": [], "env": {"TOKEN": "scoped"}}}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def interrupt(self):
            raise AssertionError("Unexpected interrupt")

        async def query(self, prompt):
            assert prompt == "Review case"

        async def receive_response(self):
            yield claude.SystemMessage("init", {"session_id": conversation})
            yield claude.StreamEvent("1", conversation, {"delta": {"type": "thinking_delta", "thinking": "private"}})
            yield claude.StreamEvent("2", conversation, {"delta": {"type": "text_delta", "text": "Reviewed"}})
            yield claude.RateLimitEvent(claude.RateLimitInfo(status="allowed"), "3", conversation)
            yield claude.ResultMessage("success", 1, 1, False, 1, conversation,
                                       usage={"input_tokens": 2, "output_tokens": 3}, result="Reviewed")

    monkeypatch.setattr(claude, "ClaudeSDKClient", Client)

    async def run():
        turn = adapters.Turn("Review case", tmp_path, "saved", lambda *event: events.append(event),
                             ids.append, asyncio.Event(), adapters.McpServer("bridge", [], {"TOKEN": "scoped"}))
        return await adapters.ClaudeAdapter().turn(Profile("p", "claude", model="sonnet", effort="medium"), turn)

    if conversation == "wrong":
        with pytest.raises(AgentError, match="expected conversation"):
            asyncio.run(run())
        assert not ids and not events
    else:
        result = asyncio.run(run())
        assert ids == ["saved"] and result.text == "Reviewed"
        assert [kind for kind, _ in events] == [
            "agent.message.delta", "agent.limits.updated", "agent.usage.updated", "agent.message.final",
        ]
        assert "private" not in repr(events)


def test_codex_sdk_approval_handler_fails_closed():
    for method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
        assert _deny_approval(method, {}) == {"decision": "decline"}
    with pytest.raises(ValueError):
        _deny_approval("item/permissions/requestApproval", {})


def test_claude_sdk_cancel_interrupts_the_turn(monkeypatch, tmp_path):
    started, stopped = [], []
    monkeypatch.setattr(claude_catalog, "launch_spec", lambda *_: (["claude.exe"], {}))

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            stopped.append("closed")

        async def query(self, _prompt):
            started.append(True)

        async def interrupt(self):
            stopped.append("interrupt")

        async def receive_response(self):
            yield claude.SystemMessage("init", {"session_id": "saved"})
            await asyncio.Event().wait()

    monkeypatch.setattr(claude, "ClaudeSDKClient", Client)

    async def run():
        cancel = asyncio.Event()
        turn = adapters.Turn("Review", tmp_path, "saved", lambda *_: None, lambda _: cancel.set(), cancel)
        await adapters.ClaudeAdapter().turn(Profile("p", "claude"), turn)

    with pytest.raises(AgentError) as caught:
        asyncio.run(run())
    assert caught.value.code == "TURN_CANCELLED"
    assert started and stopped == ["interrupt", "closed"]


@pytest.mark.parametrize("server, expected", [("oqa_studio", "allow"), ("untrusted", "reject")])
def test_acp_permission_only_checks_the_oqa_bridge(server, expected):
    decisions = []

    async def permit(session_id, tool_id, title):
        decisions.append((session_id, tool_id, title))
        return "accept"

    client = AgyClient(permission=permit)
    options = [
        PermissionOption(option_id="allow", name="Allow", kind="allow_once"),
        PermissionOption(option_id="reject", name="Reject", kind="reject_once"),
    ]
    tool = ToolCallUpdate(tool_call_id="tool", title="Read", field_meta={"serverName": server})
    result = asyncio.run(client.request_permission(options, "session", tool))
    assert result.outcome.option_id == expected
    assert decisions == ([("session", "tool", "Read")] if server == "oqa_studio" else [])


def test_codex_device_login_uses_sdk_and_does_not_retain_codes(monkeypatch):
    calls = []

    class Session:
        async def request(self, method, params=None):
            calls.append(method)
            if method == "account/login/start":
                assert params == {"type": "chatgptDeviceCode"}
                return {"type": "chatgptDeviceCode", "loginId": "login",
                        "verificationUrl": "https://auth.openai.com/codex/device", "userCode": "ABCD-1234"}
            assert method == "account/read"
            return {"account": {"type": "chatgpt", "email": "person@example.test"}}

        async def wait_for_login(self, login_id):
            assert login_id == "login"
            return True

    @asynccontextmanager
    async def session(_profile):
        yield Session()

    monkeypatch.setattr(accounts, "codex_session", session)
    attempt = accounts.Attempt("login", Profile("p", "codex"), 0)
    asyncio.run(accounts.Accounts._login(attempt))
    assert calls == ["account/login/start", "account/read"]
    assert attempt.status == "complete" and attempt.url is None and attempt.device_code is None
