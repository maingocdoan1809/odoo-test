import asyncio
from pathlib import Path
import sys
from textwrap import dedent

import pytest

from oqa_studio.agents import adapters
from oqa_studio.agents.accounts import Attempt, auth_state, skill_file, skill_version
from oqa_studio.agents.adapters import AgyAdapter, ClaudeAdapter, CodexAdapter, Turn
from oqa_studio.agents.transport import AgentError, Profile, launch_spec


def run_provider(monkeypatch, directory, provider, source, *, resume="thread-1"):
    process_calls = []

    async def fake_spawn(profile, args, *, cwd=None):
        process_calls.append(args)
        return await asyncio.create_subprocess_exec(sys.executable, "-u", "-c", dedent(source),
                                                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.PIPE, cwd=cwd)

    monkeypatch.setattr(adapters, "spawn", fake_spawn)
    events, ids = [], []
    profile = Profile("profile", provider)
    provider_adapter = {"codex": CodexAdapter(), "agy": AgyAdapter(), "claude": ClaudeAdapter()}[provider]

    async def main():
        return await asyncio.wait_for(provider_adapter.turn(profile, Turn("Review case", directory, resume,
            lambda kind, payload: events.append((kind, payload)), ids.append, asyncio.Event())), 8)

    return asyncio.run(main()), events, ids, process_calls


def test_codex_app_server_uses_read_only_resume_and_only_public_summary(monkeypatch, tmp_path):
    result, events, ids, _ = run_provider(monkeypatch, tmp_path, "codex", '''
        import json, sys
        def send(**data): print(json.dumps(data), flush=True)
        for line in sys.stdin:
            request = json.loads(line)
            assert "jsonrpc" not in request
            method, params = request["method"], request.get("params", {})
            if method == "initialized": continue
            key = request["id"]
            if method == "initialize": send(id=key, result={})
            elif method == "config/read": send(id=key, result={"config": {"mcp_servers": {}}})
            elif method == "thread/resume":
                assert params["threadId"] == "thread-1" and params["sandbox"] == "read-only"
                assert params["excludeTurns"] is True
                send(id=key, result={"thread": {"id": "thread-1"}, "sandbox": {"type": "readOnly"}, "approvalPolicy": "never"})
            elif method == "turn/start":
                send(id=key, result={"turn": {"id": "turn-1"}})
                send(method="item/reasoning/textDelta", params={"delta": "raw-private"})
                send(method="item/reasoning/summaryTextDelta", params={"itemId": "summary", "delta": "Public summary"})
                send(method="thread/tokenUsage/updated", params={"tokenUsage": {"last": {"totalTokens": 7}}})
                send(method="item/completed", params={"item": {"id": "msg", "type": "agentMessage", "text": "Reviewed"}})
                send(method="turn/completed", params={"turn": {"id": "turn-1", "status": "completed"}})
    ''')
    assert result.conversation_id == ids[0] == "thread-1"
    assert result.text == "Reviewed"
    assert [kind for kind, _ in events] == ["agent.summary.delta", "agent.usage.updated", "agent.message.final"]
    assert "raw-private" not in repr(events)


def test_agy_acp_resume_usage_and_message(monkeypatch, tmp_path):
    result, events, ids, _ = run_provider(monkeypatch, tmp_path, "agy", '''
        import json, sys
        def send(**data): print(json.dumps({"jsonrpc": "2.0", **data}), flush=True)
        for line in sys.stdin:
            r = json.loads(line)
            assert r["jsonrpc"] == "2.0"
            method, key = r["method"], r["id"]
            if method == "initialize": send(id=key, result={"agentCapabilities": {"sessionCapabilities": {"resume": True}}})
            elif method == "session/resume":
                assert r["params"]["sessionId"] == "thread-1"
                send(id=key, result={})
            elif method == "session/prompt":
                for update in ({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": "raw-private"}},
                               {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Done"}},
                               {"sessionUpdate": "usage_update", "used": 10, "size": 100}):
                    send(method="session/update", params={"sessionId": "thread-1", "update": update})
                send(id=key, result={"stopReason": "end_turn"})
    ''')
    assert result.text == "Done" and ids == ["thread-1"]
    assert any(payload.get("contextUsed") == 10 for _, payload in events)
    assert "raw-private" not in repr(events)


def test_claude_does_not_pass_prompt_or_credentials_in_argv_and_resumes(monkeypatch, tmp_path):
    result, events, ids, argv = run_provider(monkeypatch, tmp_path, "claude", '''
        import json, sys
        assert sys.stdin.read() == "Review case"
        def send(value): print(json.dumps(value), flush=True)
        send({"type": "system", "subtype": "init", "session_id": "thread-1"})
        send({"type": "stream_event", "event": {"delta": {"type": "thinking_delta", "thinking": "raw-private"}}})
        send({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": "Reviewed"}}})
        send({"type": "rate_limit_event", "rate_limit_info": {}})
        send({"type": "result", "subtype": "success", "result": "Reviewed", "usage": {"input_tokens": 1, "output_tokens": 2}})
    ''')
    assert result.text == "Reviewed" and ids == ["thread-1"]
    assert "Review case" not in argv[0] and argv[0][-2:] == ["--resume", "thread-1"]
    assert [kind for kind, _ in events] == ["agent.message.delta", "agent.limits.updated", "agent.usage.updated", "agent.message.final"]


def test_claude_does_not_replace_a_missing_conversation(monkeypatch, tmp_path):
    with pytest.raises(AgentError, match="expected conversation"):
        run_provider(monkeypatch, tmp_path, "claude", '''
            import json, sys
            sys.stdin.read()
            print(json.dumps({"type": "system", "subtype": "init", "session_id": "other-thread"}), flush=True)
        ''')


def test_login_url_detection_and_credential_masking():
    attempt = Attempt("test", Profile("p", "codex"), 123)
    attempt.parse("Visit https://auth.openai.com.evil.invalid/codex/device\nOne-time code: AAAA-BBBB")
    assert attempt.url is None
    attempt.parse("Visit https://auth.openai.com/codex/device\nEnter your one-time code:\n  AAAA-BBBB")
    assert attempt.status == "waiting" and attempt.device_code == "AAAA-BBBB"
    assert auth_state("codex", 0, "Logged in using an API key", "")["status"] == "logged_out"
    assert auth_state("agy", 0, "Signed in as person@example.org", "")["account"] == "p***@example.org"
    assert auth_state("claude", 0, '{"loggedIn": true, "email": "person@example.org"}', "")["status"] == "logged_in"


def test_process_spec_resolves_codex_npm_shim_and_strips_external_api_keys(tmp_path, monkeypatch):
    shim = tmp_path / "codex.ps1"
    shim.touch()
    script = tmp_path / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr("oqa_studio.agents.transport.shutil.which", lambda name: sys.executable if name == "node" else None)
    monkeypatch.setenv("OPENAI_API_KEY", "sensitive")
    argv, env = launch_spec(Profile("p", "codex", str(shim), str(tmp_path)), ["app-server"])
    assert argv == [sys.executable, str(script), "app-server"]
    assert "OPENAI_API_KEY" not in env and env["NO_COLOR"] == "1"


def test_agy_discovers_independently_installed_plugin_manifest(tmp_path, monkeypatch):
    monkeypatch.delenv("OQA_STUDIO_PLUGIN_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda _: tmp_path))
    root = tmp_path / ".gemini" / "config" / "plugins" / "odoo-test"
    skill = root / "skills" / "odoo-test" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Installed skill", encoding="utf-8")
    (root / "plugin.json").write_text('{"version":"2.8.0"}', encoding="utf-8")
    assert skill_file(Profile("p", "agy")) == skill
    assert skill_version(skill) == "2.8.0"
