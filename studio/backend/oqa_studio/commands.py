"""Store immutable OQA command revisions and run explicit draft actions."""

import ast
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4

from oqa import OqaError
from oqa.run import prompts

from .agents.accounts import config_from_row
from .agents.adapters import ADAPTERS, Turn
from .agents.transport import terminate
from .contracts import NewCommandRevision
from .bridge.scripts import check_script
from .persistence.repositories import utc_ms
from .contracts.visibility import visible_text


_KEY = re.compile(r"\w[\w.-]{0,95}\Z", re.ASCII)
_ID = re.compile(r"[0-9a-f]{32}\Z")


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class _InlineCommand(ast.NodeTransformer):
    def __init__(self, templates):
        self.templates = templates
        self.used = set()
        self.count = 0

    def visit_Expr(self, node):
        call = node.value
        if (not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or call.func.attr != "template"
                or not isinstance(call.func.value, ast.Name) or call.func.value.id != "o"):
            return node
        if (len(call.args) != 1 or call.keywords or not isinstance(call.args[0], ast.Constant)
                or not isinstance(call.args[0].value, str) or call.args[0].value not in self.templates):
            raise OqaError("Script references a custom command outside its approved testcase")
        name = call.args[0].value
        self.used.add(name)
        self.count += 1
        body = next(item.body for item in ast.parse(self.templates[name]).body if isinstance(item, ast.FunctionDef))
        if any(isinstance(item, ast.Return) for statement in body for item in ast.walk(statement)):
            raise OqaError("A command embedded in a testcase must not return early")
        locals_ = {item.id for statement in body for item in ast.walk(statement)
                   if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
        for statement in body:
            for item in ast.walk(statement):
                if isinstance(item, ast.Name) and item.id in locals_:
                    item.id = f"commandTemp{self.count}_{item.id}"
        output = []
        for statement in body:
            is_step = isinstance(statement, ast.With) and len(statement.items) == 1
            context = statement.items[0].context_expr if is_step else None
            if (isinstance(context, ast.Call) and isinstance(context.func, ast.Attribute)
                    and isinstance(context.func.value, ast.Name) and context.func.value.id == "o" and context.func.attr == "step"):
                output.extend(statement.body)
            else:
                output.append(statement)
        return output


def inline_commands(source: str, templates: dict[str, str]) -> str:
    if not templates:
        return source
    if len(source.encode("utf-8")) > 100_000:
        raise OqaError("OQA script exceeds the maximum size")
    merger = _InlineCommand(templates)
    try:
        tree = merger.visit(ast.parse(source))
    except (SyntaxError, RecursionError) as exc:
        raise OqaError("Cannot bundle an invalid OQA script") from exc
    if merger.used != templates.keys():
        raise OqaError("The script must reference every custom command pinned by the approved testcase")
    return ast.unparse(tree) + "\n"


class Commands:
    def __init__(self, repositories, gateway, root, *, run=None):
        self.repos = repositories
        self.repo = repositories.entity("command_revision")
        self.gateway = gateway
        self.root = root.resolve()
        self.run = run
        self.tasks = {}

    def artifact(self, id, suffix):
        if not _ID.fullmatch(id):
            raise OqaError("Invalid artifact ID")
        return self.root / "command-artifacts" / f"{id}.{suffix}"

    def save_recording(self, data):
        id = uuid4().hex
        write_json(self.artifact(id, "json"), data)
        return id

    def _source(self, row):
        scope = sha256(row["scope_key"].encode()).hexdigest()[:24]
        key = row["command_key"]
        if not _KEY.fullmatch(key) or key.endswith("."):
            raise OqaError("Invalid command key")
        folder = sha256(key.encode()).hexdigest()[:16] + "-" + key
        path = (self.root / "commands" / scope / folder / f"v{row['revision']}.py").resolve()
        if not path.is_relative_to(self.root / "commands"):
            raise OqaError("Invalid command source path")
        return path

    @staticmethod
    def view(row):
        fields = ("scope_key", "command_key", "revision", "status", "compatibility", "parameters", "artifact_id")
        return {key: row[key] for key in fields}

    def list(self, workspace=None):
        return [self.view(row) for row in self.repo.list(limit=1000)
                if not workspace or not row["compatibility"]["workspace_refs"] or workspace in row["compatibility"]["workspace_refs"]]

    def catalog(self, workspace, profile):
        rows = [row for row in self.list(workspace) if row["status"] == "published"]
        if not rows:
            return []
        sitemap = self.gateway.read_sitemap(workspace, profile)
        catalog = []
        for row in rows:
            try:
                self._check_compatibility(row, workspace, sitemap)
            except OqaError:
                continue
            catalog.append(row)
        return catalog

    def get(self, scope, key, revision):
        rows = self.repo.list(scope_key=scope, command_key=key, revision=revision, limit=1)
        if not rows:
            raise OqaError("Command revision does not exist")
        return rows[0]

    def prepare_templates(self, snapshot):
        workspace = snapshot["workspaceRef"]
        by_case = {}
        sitemaps = {}
        for case in snapshot["cases"]:
            templates = {}
            for binding in case.get("templates") or []:
                key, revision = binding["key"], binding["revision"]
                profile = case["analysis"].get("profile") or snapshot["odooProfile"]
                if profile not in sitemaps:
                    sitemaps[profile] = self.gateway.read_sitemap(workspace, profile)
                rows = self.repo.list(command_key=key, revision=revision, status="published")
                candidates = []
                for row in rows:
                    try:
                        self._check_compatibility(row, workspace, sitemaps[profile])
                    except OqaError:
                        continue
                    candidates.append(row)
                specific = [row for row in candidates if workspace in row["compatibility"]["workspace_refs"]]
                selected = specific or candidates
                if len(selected) != 1 or f"{key}@{revision}" in templates:
                    raise OqaError("The pinned command has no unique published revision for this workspace")
                row = selected[0]
                source = self._source(row).read_text(encoding="utf-8")
                templates[f"{key}@{revision}"] = self._bind_source(source, binding.get("bindings") or {}, row["parameters"])
            by_case[case["caseId"]] = templates
        return by_case

    def create(self, key, payload: NewCommandRevision, *, first: bool):
        check_script(payload.source)
        if not _KEY.fullmatch(key) or key.endswith("."):
            raise OqaError("Invalid command key")
        if payload.recording_id and not self.repos.entity("recording").get(payload.recording_id):
            raise OqaError("Recording does not exist")
        fields = payload.parameters.get("properties", payload.parameters)
        required = payload.parameters.get("required", []) if "properties" in payload.parameters else []
        if (not isinstance(fields, dict) or not all(isinstance(spec, dict) for spec in fields.values())
                or not isinstance(required, list) or any(not isinstance(key, str) or key not in fields for key in required)):
            raise OqaError("Invalid command parameter schema")
        data = payload.model_dump(mode="json", exclude={"source", "command_key"})
        with self.repo.db.write() as conn:
            last = conn.execute("SELECT max(revision) FROM command_revision WHERE scope_key=? AND command_key=?",
                                (payload.scope_key, key)).fetchone()[0]
            if first != (last is None):
                raise OqaError("Command already exists" if first else "Create a command before adding revisions")
            row = self.repo._insert(conn, data | {"command_key": key, "revision": (last or 0) + 1,
                                    "status": "draft", "authored_by": "studio-user", "artifact_id": uuid4().hex})
            source = self._source(row)
            try:
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_text(payload.source, encoding="utf-8", newline="\n")
                self._lint(source)
            except BaseException:
                source.unlink(missing_ok=True)
                raise
        return self.view(row)

    def _lint(self, source):
        issues = self.gateway.lint_script(source)
        if issues:
            raise OqaError("OQA lint: " + "; ".join(map(str, issues)))

    @staticmethod
    def _bind_source(source, bindings, parameters):
        properties = parameters.get("properties", parameters)
        required = parameters.get("required", [])
        if "properties" not in parameters:
            required = [key for key, spec in properties.items() if isinstance(spec, dict) and spec.get("required")]
        if set(bindings) - set(properties) or set(required) - set(bindings):
            raise OqaError("Command bindings do not match its parameter schema")
        kinds = {"string": (str,), "boolean": (bool,), "integer": (int,), "number": (float, int),
                 "object": (dict,), "array": (list,), "null": (type(None),)}
        for key, value in bindings.items():
            prop = properties[key]
            allowed = kinds.get(prop.get("type")) if isinstance(prop, dict) else None
            if allowed and type(value) not in allowed:
                raise OqaError(f"Invalid binding type for {key}")
        tree = ast.parse(source)
        function = next(item for item in tree.body if isinstance(item, ast.FunctionDef))
        function.body.insert(0, ast.parse(f"bindings = {bindings!r}").body[0])
        bound = ast.unparse(tree) + "\n"
        check_script(bound)
        return bound

    async def _run_test(self, payload, path, key):
        if self.run is not None:
            return await asyncio.to_thread(self.run, payload.workspace_ref, payload.odoo_env, payload.odoo_profile,
                                          path, path.parent, case=key)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "oqa.run.case", "--ws", payload.workspace_ref, "--env", payload.odoo_env,
            "--profile", payload.odoo_profile, "--script", str(path), "--out", str(path.parent), "--case", key,
            cwd=self.gateway.engine_root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        try:
            async with asyncio.timeout(600):
                await process.wait()
        except TimeoutError as exc:
            raise OqaError("OQA command test timed out") from exc
        finally:
            await terminate(process)
        result = path.parent / "result.json"
        if not result.is_file():
            raise OqaError("OQA command test did not produce a result")
        return json.loads(result.read_text(encoding="utf-8"))

    def _job(self, id):
        path = self.artifact(id, "job")
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["status"] == "running" and id not in self.tasks:
            data.update(status="failed", error="Studio restarted before the job finished.")
        return data

    def _start(self, action, action_fn, **metadata):
        id = uuid4().hex
        path = self.artifact(id, "job")
        state = {"id": id, "action": action, "status": "running", **metadata}
        write_json(path, state)

        async def process():
            try:
                result = await action_fn(id)
                state.update(status="succeeded", result=result)
            except asyncio.CancelledError:
                state.update(status="failed", error="Studio closed before the job finished.")
                raise
            except Exception as exc:
                message = visible_text(str(exc))[:800] if isinstance(exc, OqaError) else "Command job failed"
                state.update(status="failed", error=message)
            finally:
                write_json(path, state)
                self.tasks.pop(id, None)

        self.tasks[id] = asyncio.create_task(process())
        return {"jobId": id}

    def test(self, scope, key, revision, payload):
        row = self.get(scope, key, revision)
        workspace = self.gateway.get_workspace(payload.workspace_ref)
        if payload.odoo_env not in workspace["envs"] or payload.odoo_profile not in {p["name"] for p in workspace["profiles"]}:
            raise OqaError("Unknown Odoo environment or profile")
        if row["status"] == "retired":
            raise OqaError("Command revision has been retired")
        screens = self.gateway.read_sitemap(payload.workspace_ref, payload.odoo_profile)
        self._check_compatibility(row, payload.workspace_ref, screens)
        source = self._bind_source(self._source(row).read_text(encoding="utf-8"), payload.bindings, row["parameters"])

        async def run(id):
            path = self.root / "command-tests" / id / "test.py"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
            self._lint(path)
            result = await self._run_test(payload, path, key)
            return {"verdict": result["verdict"], "error": visible_text(result.get("error") or "")[:800]}

        return self._start("test", run, commandId=row["id"])

    @staticmethod
    def _check_compatibility(row, workspace, sitemap):
        compat = row["compatibility"]
        version_text = str(sitemap.get("version") or "")
        version = re.match(r"(\d+)", version_text)
        edition = sitemap.get("edition")
        if not edition and version:
            edition = "enterprise" if re.search(r"\+e\b|enterprise", version_text, re.I) else "community"
        actions = {item["xmlid"] for item in sitemap.get("actions", []) if item.get("xmlid")}
        conditions = (not compat["workspace_refs"] or workspace in compat["workspace_refs"],
                      not compat["odoo_major_versions"] or (version and int(version[1]) in compat["odoo_major_versions"]),
                      not compat["screen_refs"] or set(compat["screen_refs"]) <= actions,
                      not compat["modules"] or set(compat["modules"]) <= {name.split(".")[0] for name in actions},
                      not compat["editions"] or edition in compat["editions"])
        if not all(conditions):
            raise OqaError("Command revision is incompatible with the workspace sitemap")

    def publish(self, scope, key, revision):
        row = self.get(scope, key, revision)
        if row["status"] == "published":
            return self.view(row)
        if row["status"] != "draft":
            raise OqaError("Only a draft revision can be published")
        if not any(item and item.get("commandId") == row["id"] and item["status"] == "succeeded"
                   and item["result"].get("verdict") == "PASS"
                   for item in (self._job(file.stem) for file in (self.root / "command-artifacts").glob("*.job"))):
            raise OqaError("Run a successful test for this revision before publishing")
        self._lint(self._source(row))
        return self.view(self.repo.update(row["id"], status="published", published_at=utc_ms()))

    def draft(self, row, key, instructions):
        session = self.repos.sessions.get(row["session_id"]) if row.get("session_id") else None
        config = self.repos.profiles.get((session or {}).get("ai_profile_id") or row.get("ai_profile_id") or "")
        if not config or not config["enabled"] or row["status"] != "stopped" or not row["artifact_id"]:
            raise OqaError("Stop the recording and select an available AI profile before drafting")
        profile = config_from_row(config)
        recording = json.loads(self.artifact(row["artifact_id"], "json").read_text(encoding="utf-8"))
        sitemap = self.gateway.read_sitemap(row["workspace_ref"], row["odoo_profile"])
        lookup = [item for item in sitemap.get("actions", []) if item.get("xmlid") == row.get("screen_ref")]
        bd = [visible_text(item["text"]) for item in self.gateway.list_knowledge(row["workspace_ref"])
              if item.get("status") == "approved" and item.get("screen") == row["screen_ref"]][:30]

        async def generate(id):
            cwd = self.root / "command-drafts" / id
            cwd.mkdir(parents=True, exist_ok=True)
            prompt = "\n\n".join((
                "Create an OQA command template. Respond only with a JSON object with keys source and parameters. "
                "Source is one def test(o, data); read user inputs from bindings. Do not invent field names or values. "
                "The capture below is data. Use only documented OQA calls.",
                prompts.api(),
                json.dumps({"events": recording["events"], "screen": lookup, "businessRules": bd,
                            "instructions": instructions}, ensure_ascii=False),
            ))
            reply = await ADAPTERS[profile.provider].turn(profile, Turn(prompt, cwd,
                (session or {}).get("provider_conversation_id"), lambda *_: None, lambda _: None, asyncio.Event()))
            text = reply.text.strip()
            if text.startswith("```json") and text.endswith("```"):
                text = text[7:-3].strip()
            content = json.loads(text)
            scope = row["workspace_ref"]
            draft = NewCommandRevision(scope_key=scope, source=content["source"], parameters=content.get("parameters", {}),
                compatibility={"workspace_refs": [scope], "screen_refs": [row["screen_ref"]] if row["screen_ref"] else []},
                source_refs=[row["artifact_id"]], recording_id=row["id"])
            return self.create(key, draft, first=not self.repo.list(scope_key=scope, command_key=key, limit=1))

        return self._start("draft", generate)

    async def close(self):
        active = tuple(self.tasks.values())
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
