import asyncio
import sys
from types import SimpleNamespace

import pytest

from oqa_studio.agents import adapters, claude_catalog
from oqa_studio.agents.transport import AgentError, Profile


@pytest.fixture
def sdk(monkeypatch):
    class FakeSDKError(Exception):
        pass

    class Client:
        def __init__(self, *, options):
            state.options = options

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            state.closed = True

        async def get_server_info(self):
            if state.error:
                raise state.error
            return state.info

    state = SimpleNamespace(info=None, error=None, closed=False, error_type=FakeSDKError)
    monkeypatch.setitem(sys.modules, "claude_agent_sdk", SimpleNamespace(
        ClaudeAgentOptions=SimpleNamespace, ClaudeSDKClient=Client, ClaudeSDKError=FakeSDKError,
    ))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(claude_catalog, "launch_spec", lambda profile, args: (
        ["claude.exe"], {"CLAUDE_CONFIG_DIR": profile.config_scope},
    ))
    return state


def test_claude_catalog_uses_profile_and_advertised_efforts(sdk):
    sdk.info = {"models": [
        {"value": "default", "displayName": "Default", "supportedEffortLevels": ["low"]},
        {"value": "sonnet", "resolvedModel": "claude-sonnet-id", "displayName": "Sonnet",
         "supportedEffortLevels": ["low", "high"]},
        {"value": "haiku", "displayName": "Haiku"},
    ]}
    profile = Profile("claude", "claude", config_scope="custom", model="claude-sonnet-id")

    models = asyncio.run(adapters.ClaudeAdapter().models(profile))

    assert models == [
        {"id": "default", "label": "Default", "efforts": ["low"]},
        {"id": "sonnet", "label": "Sonnet", "efforts": ["low", "high"]},
        {"id": "haiku", "label": "Haiku", "efforts": []},
        {"id": "claude-sonnet-id", "label": "claude-sonnet-id", "efforts": ["low", "high"]},
    ]
    assert sdk.options.cli_path == "claude.exe"
    assert sdk.options.env["CLAUDE_CONFIG_DIR"] == "custom"
    assert sdk.options.env["ANTHROPIC_API_KEY"] == ""
    assert sdk.options.setting_sources == ["user", "project", "local"]
    assert sdk.options.strict_mcp_config is True
    assert sdk.options.extra_args == {"no-session-persistence": None}
    assert sdk.closed


def test_claude_catalog_keeps_saved_model_when_metadata_is_missing(sdk):
    profile = Profile("claude", "claude", model="custom-model")
    assert asyncio.run(claude_catalog.list_claude_models(profile)) == [
        {"id": "custom-model", "label": "custom-model", "efforts": []},
    ]


def test_claude_catalog_classifies_sdk_errors(sdk):
    sdk.error = sdk.error_type("private CLI diagnostics")
    with pytest.raises(AgentError, match="Could not load models from Claude Code") as caught:
        asyncio.run(claude_catalog.list_claude_models(Profile("claude", "claude")))
    assert caught.value.code == "CLI_PROTOCOL_ERROR"
    assert sdk.closed


