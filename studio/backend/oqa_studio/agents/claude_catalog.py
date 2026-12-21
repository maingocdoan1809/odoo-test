from __future__ import annotations

import asyncio
import os

from .transport import AgentError, Profile, launch_spec


def claude_options(profile: Profile, **options):
    try:
        from claude_agent_sdk import ClaudeAgentOptions
    except ImportError as exc:
        raise AgentError("CLI_UNAVAILABLE", "Claude Agent SDK is unavailable") from exc

    argv, env = launch_spec(profile, [])
    if len(argv) != 1:
        raise AgentError("CLI_UNAVAILABLE", "Select a native Claude Code executable to load models")
    # The SDK merges these overrides with the parent environment.
    env.update({key: "" for key in os.environ.keys() - env.keys()})
    return ClaudeAgentOptions(
        cli_path=argv[0],
        env=env,
        setting_sources=["user", "project", "local"],
        settings='{"disableAllHooks":true}',
        **options,
    )


async def list_claude_models(profile: Profile) -> list[dict]:
    options = claude_options(
        profile, strict_mcp_config=True,
        extra_args={"no-session-persistence": None},
    )
    from claude_agent_sdk import ClaudeSDKClient, ClaudeSDKError

    try:
        async with asyncio.timeout(12), ClaudeSDKClient(options=options) as client:
            info = await client.get_server_info()
    except TimeoutError as exc:
        raise AgentError("CLI_TIMEOUT", "Claude Code did not return model information") from exc
    except (ClaudeSDKError, OSError) as exc:
        raise AgentError("CLI_PROTOCOL_ERROR", "Could not load models from Claude Code") from exc

    models = (info or {}).get("models") or []
    catalog = [
        {"id": model["value"], "label": model.get("displayName") or model["value"],
         "efforts": model.get("supportedEffortLevels") or []}
        for model in models if model.get("value")
    ]
    if profile.model and all(row["id"] != profile.model for row in catalog):
        match = next((model for model in models if model.get("resolvedModel") == profile.model), None)
        catalog.append({"id": profile.model, "label": profile.model,
                        "efforts": (match or {}).get("supportedEffortLevels") or []})
    return catalog
