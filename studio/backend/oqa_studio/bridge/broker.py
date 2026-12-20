from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
import base64
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sys
from threading import Thread

from pydantic import BaseModel, ValidationError

from oqa import OqaError

from ..agents.adapters import McpServer
from .scripts import ScriptRejected


MAX_PAYLOAD = 1024 * 1024


@dataclass(frozen=True)
class JudgeEvidence:
    text: str
    image: bytes


@dataclass(frozen=True)
class Tool:
    description: str
    input_model: type[BaseModel]
    execute: Callable

    def describe(self, name: str) -> dict:
        return {"name": name, "description": self.description, "inputSchema": self.input_model.model_json_schema()}


class ToolRegistry:
    def __init__(self, stage: str, tools: dict[str, Tool]):
        self.stage = stage
        self.tools = dict(tools)

    def dispatch(self, method: str, params: dict) -> dict:
        if method == "tools/list":
            return {"tools": [tool.describe(name) for name, tool in self.tools.items()]}
        if method != "tools/call" or (tool := self.tools.get(str(params.get("name")))) is None:
            return self._error("Requested tool is outside the current workflow stage")
        try:
            data = tool.input_model.model_validate(params.get("arguments", {}))
            value = tool.execute(data)
            if isinstance(value, JudgeEvidence):
                content = [{"type": "text", "text": value.text},
                           {"type": "image", "mimeType": "image/png",
                            "data": base64.b64encode(value.image).decode("ascii")}]
                if len(json.dumps(content).encode()) > MAX_PAYLOAD - 4096:
                    return self._error("Judge evidence exceeds the MCP response limit")
                return {"content": content}
            result = json.dumps(value, ensure_ascii=False, default=str, allow_nan=False)
            if len(result.encode("utf-8")) > MAX_PAYLOAD - 4096:
                return self._error("Result exceeds the tool response limit; request a smaller portion")
        except ValidationError as error:
            fields = [".".join(map(str, item["loc"])) for item in error.errors()]
            return self._error("Invalid tool input: " + ", ".join(fields))
        except (OqaError, ScriptRejected) as error:
            return self._error(str(error)[:2000])
        return {"content": [{"type": "text", "text": result}]}

    @staticmethod
    def _error(message: str) -> dict:
        return {"isError": True, "content": [{"type": "text", "text": message}]}


@contextmanager
def scoped_server(registry: ToolRegistry):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            header = self.headers.get("Authorization", "").encode("utf-8")
            if self.path != "/tool" or not hmac.compare_digest(header, f"Bearer {token}".encode()):
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "-1"))
                if not 0 < length <= MAX_PAYLOAD:
                    self.send_error(413)
                    return
                self.connection.settimeout(10)
                request = json.loads(self.rfile.read(length))
                if not isinstance(request, dict) or not isinstance(request.get("params", {}), dict):
                    raise ValueError("Malformed bridge request")
                answer = registry.dispatch(request.get("method"), request.get("params", {}))
                wire = json.dumps(answer, ensure_ascii=False, allow_nan=False).encode()
            except (UnicodeError, ValueError, OSError):
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(wire)))
            self.end_headers()
            self.wfile.write(wire)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield McpServer(sys.executable, ["-B", "-m", "oqa_studio.bridge.stdio"], {
                "OQA_BRIDGE_PORT": str(server.server_port), "OQA_BRIDGE_TOKEN": token,
                "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            })
        finally:
            server.shutdown()
            thread.join()
