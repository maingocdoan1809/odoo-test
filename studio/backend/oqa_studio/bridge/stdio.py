"""Synchronous MCP stdio relay for a single Studio turn."""

import json
import os
import sys
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener


def relay(method: str, params: dict) -> dict:
    port = int(os.environ["OQA_BRIDGE_PORT"])
    if port < 1 or port > 65535:
        raise ValueError("Invalid bridge port")
    data = json.dumps({"method": method, "params": params}, ensure_ascii=False).encode()
    request = Request(f"http://127.0.0.1:{port}/tool", data=data, headers={
        "Authorization": "Bearer " + os.environ["OQA_BRIDGE_TOKEN"], "Content-Type": "application/json"})
    with build_opener(ProxyHandler({})).open(request, timeout=120) as response:
        return json.loads(response.read(1024 * 1024 + 4096))


def response(frame: dict) -> dict | None:
    if "id" not in frame:
        return None
    message = {"jsonrpc": "2.0", "id": frame["id"]}
    method, params = frame.get("method"), frame.get("params") or {}
    try:
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2024-11-05"), "capabilities": {"tools": {}},
                      "serverInfo": {"name": "oqa-studio", "version": "1.0.0"}}
        elif method == "ping":
            result = {}
        elif method in {"tools/list", "tools/call"}:
            result = relay(method, params)
        else:
            return {**message, "error": {"code": -32601, "message": "MCP method is unavailable"}}
    except (OSError, URLError, ValueError, KeyError, TypeError):
        return {**message, "error": {"code": -32000, "message": "OQA bridge is unavailable"}}
    return {**message, "result": result}


def main() -> None:
    max_frame = 1024 * 1024
    while line := sys.stdin.buffer.readline(max_frame + 1):
        if len(line) > max_frame:
            return
        try:
            frame = json.loads(line)
            reply = response(frame) if isinstance(frame, dict) else None
        except (ValueError, UnicodeError):
            continue
        if reply is not None:
            sys.stdout.buffer.write((json.dumps(reply, ensure_ascii=False) + "\n").encode())
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
