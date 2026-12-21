"""Calls existing OQA modules and a separate Windows runner from Studio."""

from collections.abc import Iterable, Mapping
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import RLock
from hashlib import sha256
from copy import deepcopy
from time import monotonic
from oqa.run import judge

from oqa import OqaError, analyze, intake, paths, replay, report, store, workbook, workspace
from oqa.odoo import formplan, sitemap
from oqa.run import batch, envcheck, gates, lint, readiness
from oqa.ui.shadow import action_defaults

from .contracts import OqaAnalysis
from .oqa_locator import locate_oqa_root


_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\Z")


class OqaGateway:
    def __init__(self, artifact_root: Path, *, engine_root: Path | None = None):
        self.artifact_root = artifact_root.resolve()
        self.engine_root = engine_root or locate_oqa_root()
        self._workspace_write = RLock()
        self._runner_launch = RLock()
        self._cache_lock = RLock()
        self._clients = {}
        self._checks = {}
        self._check_locks = [RLock() for _ in range(32)]
        self._generation = 0

    def hybrid_file(self, sid, cid):
        if not _NAME.fullmatch(sid) or sid in (".", ".."):
            raise OqaError("Invalid session")
        return self.artifact_root / sid / "hybrid" / (sha256(cid.encode()).hexdigest() + ".json")

    def check_hybrid_review(self, sid):
        """Refresh the read-only prerequisites after the operator edits a case."""
        gate = self.environment_gate(sid)
        if gate["unresolved"]:
            raise OqaError("Unresolved environment requirements: " + ", ".join(gate["unresolved"]))
        if self.check_environment(sid, language="sync")["lang"]["mismatch"]:
            raise OqaError("Odoo language requires review")
        seen = set()
        while True:
            page = self.read_case_sitemap(sid)
            if page["complete"]:
                return
            part = (page["screen"], page["part"])
            if part in seen:
                raise OqaError("Sitemap gate made no progress")
            seen.add(part)

    def install_hybrid(self, sid, cid, payload, confirmed, *, regression_attempt=None):
        from oqa.hybrid.service import digest

        native = self._session(sid)
        config = native["data"]
        case = store.case(sid, cid)
        profile = (case["analysis"] or {}).get("profile") or config.get("profile") or "admin"

        def identity(rpc):
            info = rpc._post("/web/session/get_session_info", {})
            return {"db": rpc.db, "uid": rpc.uid, "company": (info.get("user_companies") or {}).get("current_company")}

        binding = self._read_rpc(sid, identity, profile)
        binding.update(sid=sid, case=cid, ws=native["ws"], env=config.get("env") or "main",
                       profile=profile, confirmed=confirmed)
        recipe = dict(payload, binding=binding)
        if regression_attempt is not None:
            if not re.fullmatch(r"[0-9a-f]{32}", regression_attempt):
                raise OqaError("Invalid Hybrid regression attempt")
            report_path = self.hybrid_file(sid, cid).with_suffix(f".{regression_attempt}.report.json")
            if not report_path.is_file():
                raise OqaError("The regression baseline report is unavailable")
            baseline = json.loads(report_path.read_text(encoding="utf8"))
            if (baseline["status"] != "PASS" or baseline["pending"] or baseline["token"]["attempt"] != regression_attempt
                    or baseline["binding"] != binding or baseline["expected"] != payload["expected"]
                    or [{k: v for k, v in c.items() if k != "locator"} for c in baseline["commands"]]
                    != [{k: v for k, v in c.items() if k != "locator"} for c in payload["commands"]]):
                raise OqaError("Regression requires a passed attempt with the same approved commands and expectations")
            recipe["commands"] = baseline["commands"]
        self.approve_hybrid(sid, cid, recipe, digest(recipe), regression=regression_attempt is not None)

    def approve_hybrid(self, sid, cid, recipe, approval, *, regression=False):
        """Operator entry only. The agent bridge cannot grant itself approval."""
        from oqa.hybrid.service import digest
        from oqa.daemon.browser import approved_plan
        binding = recipe["binding"]
        confirmed, plan = approved_plan(sid, cid, binding["ws"], binding["env"], binding["profile"])
        if (binding.get("sid") != sid or binding.get("case") != cid
                or binding.get("confirmed") != confirmed or approval != digest(recipe)
                or sorted({c["step"] for c in recipe["commands"]}) != plan["steps"]):
            raise OqaError("Hybrid approval mismatch")
        with self._runner_launch:
            path = self.hybrid_file(sid, cid)
            path.parent.mkdir(parents=True, exist_ok=True)
            spec = dict(recipe=recipe, approval=approval, regression=regression)
            if path.exists():
                from oqa.hybrid.service import journal
                from oqa.hybrid.runner import last, FINAL
                existing = json.loads(path.read_text(encoding="utf8"))
                if existing == spec:
                    return
                previous = existing["recipe"]
                with journal(previous["binding"]).locked() as log:
                    state = last(log)
                    if state and (state["pending"] or state["status"] not in FINAL):
                        raise OqaError("An active hybrid attempt cannot be replaced")
            staged = path.with_suffix(".tmp")
            staged.write_text(json.dumps(spec), encoding="utf8")
            staged.replace(path)

    def hybrid_control(self, sid, cid, action, **options):
        from oqa.hybrid.cli import control
        from oqa.hybrid.journal import Blocked
        path = self.hybrid_file(sid, cid)
        if not path.is_file():
            raise OqaError("Hybrid case requires separate approval")
        spec = json.loads(path.read_text(encoding="utf8"))
        binding = spec["recipe"]["binding"]
        if binding["sid"] != sid or binding["case"] != cid:
            raise OqaError("Wrong hybrid case")
        try:
            result = control(action=action, **spec, **options)
        except Blocked as exc:
            raise OqaError(str(exc)) from exc
        if action == "export" or result["status"] in {"PASS", "FAIL", "BLOCKED", "STOPPED"}:
            attempt = result["token"]["attempt"]
            if not _NAME.fullmatch(attempt):
                raise OqaError("Invalid hybrid attempt")
            path.with_suffix(f".{attempt}.report.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")
        return result

    def evidence_root(self, sid: str) -> Path:
        from oqa.run.context import session_dir

        self._session(sid)
        return session_dir(sid) / "cases"

    def review_queues(self, sid: str) -> tuple[dict, dict]:
        self._session(sid)
        return batch.pending_triage(sid), batch.pending_reviews(sid)

    def _file(self, value: Path, suffixes: set[str]) -> Path:
        file = Path(value).resolve(strict=True)
        if not file.is_relative_to(self.artifact_root) or not file.is_file() or file.suffix.lower() not in suffixes:
            raise OqaError("File is outside the Studio artifact directory or has an unsupported format")
        return file

    def _output(self, value: Path, suffix: str) -> Path:
        file = Path(value).resolve()
        if not file.is_relative_to(self.artifact_root) or file.suffix.lower() != suffix:
            raise OqaError("Output is outside the Studio artifact directory or has an unsupported format")
        return file

    @staticmethod
    def _session(sid: str) -> dict:
        if not _NAME.fullmatch(sid):
            raise OqaError("Invalid OQA session ID")
        session = store.session(sid)
        if session is None:
            raise OqaError("OQA session was not found")
        return session

    def session(self, sid: str) -> dict:
        return self._session(sid)

    def _editable(self, sid: str) -> dict:
        session = self._session(sid)
        if session["phase"] not in {"ANALYZE", "REVIEW"} or batch.active(sid):
            raise OqaError("Only a draft OQA session can be changed")
        return session

    @staticmethod
    def _profile(data: Mapping, name: str) -> dict:
        if not _NAME.fullmatch(name) or name not in (data.get("profiles") or {}):
            raise OqaError("Unknown workspace profile")
        return data["profiles"][name]

    def list_workspaces(self) -> list[dict]:
        return [self.get_workspace(name) for name in workspace.names()]

    def get_workspace(self, name: str) -> dict:
        data = workspace.load(name)
        keys = set(workspace.secret_keys(name))
        envs = {env: {"url": item.get("url", ""), "db": item.get("db", "")}
                for env, item in data["envs"].items()}
        profiles = [{"name": profile, "login": value.get("login") or "", "language": value.get("language"),
                     "credential_envs": sorted(env for env in envs if f"{env}/{profile}" in keys)}
                    for profile, value in sorted(data["profiles"].items())]
        return {"id": name, "envs": envs, "profiles": profiles, "workers": data.get("workers")}

    def update_workspace(self, name: str, *, envs: Mapping | None = None, workers: int | None = None) -> dict:
        with self._workspace_write:
            data = workspace.load(name)
            if envs is not None:
                if not envs or any(not _NAME.fullmatch(key) for key in envs):
                    raise OqaError("Workspace requires valid environment names")
                data["envs"] = {key: {**data["envs"].get(key, {}), **dict(value)} for key, value in envs.items()}
            if workers is not None:
                if not 1 <= workers <= 16:
                    raise OqaError("Worker count must be between 1 and 16")
                data["workers"] = workers
            workspace.save(name, data)
            self.invalidate_workspace(name)
            return self.get_workspace(name)

    def save_profile(self, name: str, profile: str, *, login: str | None = None, language: str | None = None,
                     passwords: Mapping[str, str] | None = None, create: bool = False) -> dict:
        if not _NAME.fullmatch(profile):
            raise OqaError("Invalid workspace profile name")
        with self._workspace_write:
            data = workspace.load(name)
            if create == (profile in data["profiles"]):
                raise OqaError("Workspace profile already exists" if create else "Unknown workspace profile")
            if create and not login:
                raise OqaError("A login is required to create a profile")
            passwords = passwords or {}
            if set(passwords) - set(data["envs"]):
                raise OqaError("Credential references an unknown environment")
            changes = {key: value for key, value in (("login", login), ("language", language)) if value is not None}
            data["profiles"][profile] = {**data["profiles"].get(profile, {}), **changes}
            workspace.save(name, data)
            self.invalidate_workspace(name)
            for env, password in passwords.items():
                workspace.set_secret(workspace.secret_key(name, env, profile), password)
            self.invalidate_workspace(name)
            return next(item for item in self.get_workspace(name)["profiles"] if item["name"] == profile)

    def check_workspace(self, name: str) -> list[dict]:
        data = workspace.load(name)
        results = []
        for env in data["envs"]:
            for profile in data["profiles"]:
                try:
                    rpc = batch.rpc_for(data, env, profile)
                    result = {"ok": True, "detail": f"Odoo {rpc.server_version()} · {rpc.db}"}
                except (OqaError, OSError) as err:
                    url = (data["envs"].get(env) or {}).get("url") or env
                    reason = str(err).splitlines()[0][:180] if str(err) else "connection refused"
                    result = {"ok": False, "detail": f"Không kết nối được Odoo ({url}): {reason}"}
                results.append({"env": env, "profile": profile, **result})
        return results

    def environment_preflight(self, name: str, env: str, profile: str) -> list[dict]:
        """Case-independent environment checks shown between upload and analysis. Reads only; nothing is written to Odoo.
        Takes the Studio session's workspace, env and profile: the OQA session does not exist before the first analysis."""
        data = workspace.load(name)
        items = []

        def add(item_id, label, ok, detail, required=True):
            items.append({"id": item_id, "label": label, "ok": bool(ok), "required": required, "detail": detail})

        saved = set(workspace.secret_keys(name))
        if profile not in (data.get("profiles") or {}):
            add("profile", f"Profile {profile}", False, f"Workspace {name} chưa có profile {profile}")
        elif f"{env}/{profile}" not in saved:
            add("profile", f"Profile {profile}", False, f"Chưa lưu mật khẩu cho {profile} trên môi trường {env}")
        else:
            add("profile", f"Profile {profile}", True, f"Đã lưu mật khẩu trên môi trường {env}")
        rpc = None
        try:
            rpc = batch.rpc_for(data, env, profile)
            add("odoo", "Kết nối Odoo", True, f"Odoo {rpc.server_version()} · {rpc.db}")
        except (OqaError, OSError) as err:
            url = (data.get("envs", {}).get(env) or {}).get("url") or env
            reason = str(err).splitlines()[0][:160] if str(err) else "connection refused"
            add("odoo", "Kết nối Odoo", False, f"Không kết nối được {url}: {reason}")
        if rpc is not None:
            try:
                lang = rpc.call("res.users", "read", [[rpc.uid]], {"fields": ["lang"]})[0].get("lang")
                add("lang", "Ngôn ngữ user Odoo", True, f"Đang là {lang}. Tự đồng bộ theo testcase khi phân tích", required=False)
            except Exception as err:  # noqa: BLE001 - informational check
                add("lang", "Ngôn ngữ user Odoo", False, f"Không đọc được: {str(err).splitlines()[0][:120]}", required=False)
        site = sitemap.load(name, profile)
        count = len((site or {}).get("actions") or [])
        add("sitemap", "Sitemap màn hình", count > 0, f"{count} màn hình" if count else "Chưa dựng sitemap, vào Workspace để làm mới")
        cfg = (data.get("pgadmin") or {}).get(env) or {}
        if not cfg.get("url"):
            add("pgadmin", "PgAdmin", False, "Workspace chưa cấu hình PgAdmin. Case đọc DB sẽ bị chặn", required=False)
        elif not readiness._pgadmin_reachable(cfg["url"]):
            add("pgadmin", "PgAdmin", False, f"{cfg['url']} không phản hồi. Case đọc DB sẽ bị chặn", required=False)
        else:
            add("pgadmin", "PgAdmin", True, f"{cfg['url']} phản hồi", required=False)
        return items

    def read_sitemap(self, name: str, profile: str = "admin") -> dict:
        self._profile(workspace.load(name), profile)
        return {**(sitemap.load(name, profile) or {}), "profile": profile}

    def refresh_sitemap(self, name: str, env: str = "main", profile: str = "admin") -> dict:
        before = self.read_sitemap(name, profile)
        data = sitemap.build(batch.rpc_for(workspace.load(name), env, profile), name, profile)
        old = {item["xmlid"]: item for item in before.get("actions", []) if item.get("xmlid")}
        new = {item["xmlid"]: item for item in data.get("actions", []) if item.get("xmlid")}
        return {**data, "profile": profile, "diff": {"added": sorted(new.keys() - old.keys()),
                "removed": sorted(old.keys() - new.keys()),
                "changed": sorted(key for key in old.keys() & new.keys() if old[key] != new[key])}}

    def list_knowledge(self, name: str) -> list[dict]:
        workspace.load(name)
        return store.knowledge(name)

    def add_knowledge(self, name: str, text: str, **metadata):
        workspace.load(name)
        return store.add_knowledge(name, text, **metadata)

    def update_knowledge(self, name: str, knowledge_id: str, **values) -> None:
        if set(values) - {"text", "status", "model", "screen", "scope"}:
            raise OqaError("Unsupported workspace knowledge update")
        item = next((item for item in self.list_knowledge(name) if item["id"] == knowledge_id), None)
        if item is None or item["ws"] != name:
            raise OqaError("Workspace knowledge entry was not found")
        if values:
            store.set_knowledge(knowledge_id, **values)

    def retire_knowledge(self, name: str, knowledge_id: str) -> None:
        self.update_knowledge(name, knowledge_id, status="rejected")

    def new_session(self, name: str, workbook_path: Path, *, env: str = "main", profile: str = "admin",
                    refs: Iterable[Path] = (), judge_mode: str = "selective", header_read: bool = True) -> dict:
        """header_read=False leaves the case list empty: the AI reads the workbook itself and maps it with read_layout."""
        if judge_mode not in {"selective", "all", "off"}:
            raise OqaError("Invalid judge mode")
        file = self._file(workbook_path, {".xlsx", ".xlsm"})
        data = workspace.load(name)
        self._profile(data, profile)
        workspace.env(data, env)
        if not sitemap.load(name, profile):
            raise OqaError(f"OQA sitemap is missing for {name}/{profile}; reload it before intake")
        references = [str(self._file(ref, {".xlsx", ".xlsm", ".md", ".txt", ".pdf", ".docx"})) for ref in refs]
        try:
            cases = workbook.read(file) if header_read else []
        except OqaError:
            cases = []
        sid = store.new_session(name, file, {"env": env, "profile": profile, "mode": "coordinator", "judge": judge_mode != "off", "judge_mode": judge_mode,
                                             "refs": references, "files_dir": str(file.parent)})
        if cases and all(case["steps"] or case["expected"] for case in cases):
            store.add_cases(sid, cases)
            store.event(sid, "intake", data={"cases": len(cases), "how": "header"})
            return {"session": sid, "cases": len(cases), "read_by": "header", "audit": intake.audit(sid)}
        return {"session": sid, "cases": 0, "read_by": "none"}

    def dump_workbook(self, sid: str) -> str:
        path = self._file(self._session(sid)["workbook"], {".xlsx", ".xlsm"})
        return workbook.LAYOUT_PROMPT + "\n\n" + workbook.dump(path)

    def read_layout(self, sid: str, layout: list[dict] | dict) -> dict:
        path = self._file(self._editable(sid)["workbook"], {".xlsx", ".xlsm"})
        cases = workbook.read_by_layout(path, layout if isinstance(layout, list) else [layout])
        store.add_cases(sid, cases)
        store.event(sid, "intake", data={"cases": len(cases), "how": "layout"})
        return {"session": sid, "cases": len(cases), "audit": intake.audit(sid)}

    def cases(self, sid: str) -> list[dict]:
        self._session(sid)
        return store.cases(sid)

    def patch_cases(self, sid: str, items: list[dict]) -> dict:
        self._editable(sid)
        original = {case["id"]: case["raw"] for case in store.cases(sid)}
        result = intake.patch(sid, items)
        for cid in set(result["patched"]):
            if store.case(sid, cid)["raw"] != original[cid]:
                store.update_case(sid, cid, analysis=None, status="NEW")
        return result

    def add_cases(self, sid: str, items: list[dict]) -> None:
        self._editable(sid)
        raws = [{"sheet": "", "row": "", "title": "", "precondition": "", "steps": "", "expected": "",
                 "role": "", "data": "", **item} for item in items]
        known = {case["id"] for case in store.cases(sid)}
        for raw in raws:
            if not raw.get("id"):
                raise OqaError("Every testcase needs an ID")
            if raw["id"] in known:
                raise OqaError("Cannot add a duplicate OQA testcase ID")
            known.add(raw["id"])
            raw.setdefault("key", raw["id"])
            raw.setdefault("rows", [raw["row"]] if raw["row"] else [])
        store.add_cases(sid, raws)

    def drop_cases(self, sid: str, ids: Iterable[str]) -> dict:
        self._editable(sid)
        return intake.drop(sid, list(ids))

    def select_cases(self, sid: str, ids: Iterable[str]) -> None:
        session = self._editable(sid)
        picked = set(ids)
        cases = store.cases(sid)
        known = {case["id"] for case in cases}
        if picked - known:
            raise OqaError("Case selection contains an unknown OQA ID")
        if session["phase"] == "REVIEW":
            store.select_review_cases(sid, {cid: cid in picked for cid in known})
        else:
            for case in cases:
                selected = case["id"] in picked
                if bool(case["selected"]) != selected:
                    store.update_case(sid, case["id"], selected=int(selected))

    def runner_active(self, sid: str) -> bool:
        self._session(sid)
        return batch.active(sid)

    def repair_queue(self, sid: str, scripts: Path) -> list[dict]:
        from oqa.run import repair

        self._session(sid)
        path = scripts.resolve(strict=True)
        if not path.is_relative_to(self.artifact_root) or not path.is_dir():
            raise OqaError("Repair scripts must be inside the Studio artifact directory")
        return repair.queue(sid, str(path))

    def start_repair(self, sid: str, scripts: Path, log_path: Path, approved: set[str], *, parallel: int = 1) -> subprocess.Popen:
        with self._runner_launch:
            targets = {item["case"] for item in self.repair_queue(sid, scripts) if item["edited"]}
            if not targets or targets - approved:
                raise OqaError("No edited repair scripts within the approved case selection")
            args = self._runner_args(sid, scripts, targets, parallel, False)
            return self._spawn(args + ["--repair"], log_path)

    def analysis_prompt(self, sid: str, ids: Iterable[str] | None = None) -> str:
        self._editable(sid)
        context = analyze._ctx(sid)
        cases = analyze.pending(sid, set(ids) if ids is not None else None)
        return analyze.build_prompt(context, cases)[0]

    def validate_analysis(self, sid: str, answers: list[dict | OqaAnalysis], *, ids: Iterable[str] | None = None) -> list[dict]:
        self._editable(sid)
        items = [OqaAnalysis.model_validate(item).model_dump(mode="json", exclude_none=True) for item in answers]
        given = {item["id"] for item in items}
        allowed = {item["id"] for item in analyze.pending(sid)}
        if not given or len(given) != len(items) or given - allowed or (ids is not None and given != set(ids)):
            raise OqaError("Analysis must reference each requested selected testcase ID exactly once")
        return items

    def import_analysis(self, sid: str, answers: list[dict | OqaAnalysis], *, ids: Iterable[str] | None = None) -> dict:
        wanted = None if ids is None else list(ids)
        return analyze.import_answer(sid, self.validate_analysis(sid, answers, ids=wanted), ids=wanted)

    def invalidate_workspace(self, name: str) -> None:
        with self._cache_lock:
            for key in list(self._clients):
                if key[0] == name:
                    del self._clients[key]
            self._generation += 1
            self._checks.clear()

    def _rpc_for_session(self, sid, profile=None):
        session = self._session(sid)
        data = session["data"]
        name, env = session["ws"], data.get("env") or "main"
        profile = profile or data.get("profile") or "admin"
        key = (name, env, profile)
        with self._cache_lock:
            entry = self._clients.get(key)
            if not entry or monotonic() - entry[0] > 1800:
                rpc = batch.rpc_for(workspace.load(name), env, profile)
                self._clients[key] = monotonic(), rpc
                if len(self._clients) > 64:
                    self._clients.pop(next(iter(self._clients)))
            return self._clients[key][1]

    def _read_rpc(self, sid, operation, profile=None):
        # Retry read-only operations once. Never replay a write on transport failure.
        for attempt in range(2):
            try:
                rpc = self._rpc_for_session(sid, profile) if profile else self._rpc_for_session(sid)
                return operation(rpc)
            except (OqaError, ConnectionError, TimeoutError) as exc:
                if isinstance(exc, OqaError) and not re.search(
                    r"session expired|session_expired|sessionexpired|connection|timed out|remote end closed|not authenticated|does not answer",
                    str(exc), re.I
                ):
                    raise
                self.invalidate_workspace(self._session(sid)["ws"])
                if attempt:
                    raise

    def judge_pending(self, sid):
        self._session(sid)
        return judge.pending(sid)

    def judge_pack(self, sid, case_id, role):
        self._session(sid)
        return judge.render(sid, case_id, role)

    def judge_image(self, sid, case_id, role):
        self._session(sid)
        _, _, pack = judge.load_pack(sid, case_id)
        image = pack["roles"][role]
        path = Path(image["image"]).resolve(strict=True)
        if not path.is_relative_to(self.evidence_root(sid).resolve()) or path.name != f"view_{role}.png":
            raise OqaError("Invalid judge image path")
        data = path.read_bytes()
        if sha256(data).hexdigest() != image["image_sha256"]:
            raise OqaError("Judge image has changed")
        return data

    def submit_judge(self, sid, case_id, role, answer, *, agent):
        self._session(sid)
        with self._runner_launch:
            result = judge.submit(sid, case_id, role, agent, answer)
            if result.get("accepted") and not judge.pending(sid):
                batch.finish_if_ready(sid)
            return result

    def check_environment(self, sid: str, *, language: str = "check") -> dict:
        if language not in {"check", "sync", "accept"}:
            raise OqaError("Unknown environment language action")
        def check(rpc):
            lang = gates.check_and_sync_lang(sid, rpc, sync=language == "sync", accept=language == "accept")
            return {"lang": lang, "likely_blocked": envcheck.check(sid, rpc)}
        if language == "check":
            return self._read_rpc(sid, check)
        try:
            return check(self._rpc_for_session(sid))
        finally:
            self.invalidate_workspace(self._session(sid)["ws"])

    def environment_gate(self, sid: str) -> dict:
        self._session(sid)
        return readiness.view(sid)

    def waive_environment(self, sid: str, requirement: str, reason: str) -> dict:
        self._editable(sid)
        readiness.waive(sid, requirement, reason)
        return self.environment_gate(sid)

    def read_case_sitemap(self, sid: str, *, screen: str | None = None, part: int | None = None) -> dict:
        return self._read_rpc(sid, lambda rpc: gates.read_sitemap(sid, rpc, screen=screen, part=part))

    def form_plan(self, sid: str, action: str, steps: list[dict], *, record_id: int | None = None) -> dict:
        session = self._session(sid)
        return self._read_rpc(sid, lambda rpc: self._plan(rpc, session, action, steps, record_id))

    @staticmethod
    def _plan(rpc, session, action, steps, record_id):
        profile = session["data"].get("profile") or "admin"
        screen = sitemap.screen(rpc, session["ws"], profile, action)
        view = (screen.get("views") or {}).get("form")
        if view is None:
            raise OqaError("The selected Odoo action has no form view")
        context = None if record_id else action_defaults(rpc, action)
        return formplan.plan(rpc, screen["model"], view, steps, record_id=record_id, context=context)

    def strategy_hash(self, sid: str) -> str:
        self._session(sid)
        return analyze.strategy_hash(sid)

    @staticmethod
    def _ready(sid, rpc, ids=None):
        # The cached login context alone cannot detect a language change in Odoo.
        if getattr(rpc, "uid", None):
            users = rpc.search_read("res.users", [["id", "=", rpc.uid]], ["lang"], limit=1)
            if not users or users[0]["lang"] != rpc.user_context.get("lang"):
                raise OqaError("Odoo session expired or language changed")
        gates.require_ready(sid, rpc=rpc, ids=ids)

    def confirm(self, sid: str, expected_hash: str, approved_by: str) -> None:
        self._editable(sid)
        if not approved_by.strip():
            raise OqaError("OQA approval must identify the user")
        self._read_rpc(sid, lambda rpc: self._ready(sid, rpc))
        analyze.confirm(sid, expected_hash, by=approved_by)

    def lint_script(self, script: Path) -> list[str]:
        return lint.check(self._file(script, {".py"}).read_text(encoding="utf-8-sig"))

    def preflight(self, sid: str, case_id: str, script: Path) -> dict:
        session = self._session(sid)
        case = store.case(sid, case_id)
        if case is None or not case["selected"]:
            raise OqaError("OQA testcase is not selected")
        source = self._file(script, {".py"}).read_text(encoding="utf-8-sig")
        profile = (case["analysis"] or {}).get("profile") or session["data"].get("profile") or "admin"
        env = session["data"].get("env") or "main"
        key = (sid, case_id, sha256(source.encode()).digest(), env, profile,
               repr(case["analysis"]), repr(case.get("raw")), session["data"].get("confirmed"))
        # Single-flight identical checks, without blocking other sessions on network I/O.
        with self._check_locks[hash(key) % len(self._check_locks)]:
            with self._cache_lock:
                generation = self._generation
                hit = self._checks.get(key)
                if hit and monotonic() - hit[0] < 1800:
                    return deepcopy(hit[1])
            blocked, warnings = self._read_rpc(sid, lambda rpc: batch.precheck(
                sid, case, source, rpc=rpc, ws=session["ws"], profile=profile), profile)
            result = {"blocked": blocked, "warnings": warnings}
            with self._cache_lock:
                if blocked or generation != self._generation:
                    return result
                if len(self._checks) >= 2048:
                    self._checks.pop(next(iter(self._checks)))
                self._checks[key] = monotonic(), deepcopy(result)
            return result

    def _runner_args(self, sid: str, scripts: Path, ids: set[str] | None, parallel: int, headed: bool) -> list[str]:
        session = self._session(sid)
        path = scripts.resolve(strict=True)
        if not path.is_relative_to(self.artifact_root) or not path.is_dir():
            raise OqaError("Script directory is outside the Studio artifact directory")
        if not 1 <= parallel <= 16:
            raise OqaError("Worker count must be between 1 and 16")
        analyze.require_confirmed(sid)
        # OQA's CLI treats an empty set as all cases. Reject it for an explicitly scoped request.
        if ids is not None and (not ids or any("," in case_id for case_id in ids)):
            raise OqaError("Invalid empty or ambiguous OQA case selection")
        selected = {case["id"] for case in self._runnable_cases(sid)}
        if any(self.hybrid_file(sid, cid).is_file() for cid in (selected if ids is None else ids)):
            raise OqaError("Hybrid cases must run through the hybrid worker")
        if ids is not None and ids - selected:
            raise OqaError("Requested OQA cases are not selected")
        if batch.active(sid):
            raise OqaError("A runner is already active for this OQA session")
        self._read_rpc(sid, lambda rpc: self._ready(sid, rpc, ids=ids))
        args = [sys.executable, "-B", "-m", "oqa_studio.runner_process", "--control", str(self._control_path(sid)),
                "--session", sid, "--scripts", str(path),
                "--env", session["data"].get("env") or "main", "--parallel", str(parallel)]
        if ids is not None:
            args += ["--cases", ",".join(sorted(ids))]
        if headed:
            args.append("--headed")
        return args

    @staticmethod
    def _runnable_cases(sid: str) -> list[dict]:
        return [case for case in store.cases(sid) if case["selected"] and case["status"] != "SKIPPED"
                and (case.get("analysis") or {}).get("verdict") != "skip"]

    def start_batch(self, sid: str, scripts: Path, log_path: Path, *, ids: Iterable[str] | None = None,
                    parallel: int = 1, headed: bool = False) -> subprocess.Popen:
        targets = None if ids is None else set(ids)
        with self._runner_launch:
            args = self._runner_args(sid, scripts, targets, parallel, headed)
            return self._spawn(args, log_path)

    def _spawn(self, args: list[str], log_path: Path) -> subprocess.Popen:
        log = self._output(log_path, ".log")
        log.parent.mkdir(parents=True, exist_ok=True)
        control = Path(args[args.index("--control") + 1])
        control.parent.mkdir(parents=True, exist_ok=True)
        try:
            with control.open("xb"):
                pass
        except FileExistsError as exc:
            raise OqaError("Studio already owns a runner launch for this OQA session") from exc
        python_path = os.pathsep.join(filter(None, [str(Path(__file__).resolve().parents[1]), os.environ.get("PYTHONPATH")]))
        try:
            control.with_suffix(".stop").unlink(missing_ok=True)
            with log.open("ab") as output:
                return subprocess.Popen(args, cwd=self.engine_root, stdin=subprocess.DEVNULL, stdout=output,
                                        stderr=subprocess.STDOUT, env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": python_path},
                                        **paths.popen_group())
        except OSError:
            control.unlink(missing_ok=True)
            raise

    def _control_path(self, sid: str) -> Path:
        return self._output(self.artifact_root / ".runner-control" / f"{sid}.log", ".log")

    def stop(self, sid: str) -> None:
        with self._runner_launch:
            session = self._session(sid)
            control = self._control_path(sid)
            if control.is_file():
                control.with_suffix(".stop").touch()
            elif batch.active(sid):
                raise OqaError("This OQA runner is managed outside Studio; use its dashboard to stop it")
            elif session["phase"] == "RUN":
                batch.stop(sid, reason="user")

    def resume(self, sid: str, scripts: Path, log_path: Path, **options) -> subprocess.Popen:
        if self._session(sid)["phase"] not in {"STOPPED", "RUN"}:
            raise OqaError("Only a stopped or interrupted OQA session can resume")
        return self.start_batch(sid, scripts, log_path, **options)

    def rerun(self, sid: str, scripts: Path, log_path: Path, *, ids: Iterable[str] = (),
              failed_only: bool = False, parallel: int = 1, headed: bool = False) -> subprocess.Popen:
        with self._runner_launch:
            return self._rerun(sid, scripts, log_path, set(ids), failed_only, parallel, headed)

    def _rerun(self, sid: str, scripts: Path, log_path: Path, targets: set[str], failed_only: bool,
               parallel: int, headed: bool) -> subprocess.Popen:
        if self._session(sid)["phase"] not in {"STOPPED", "DONE"}:
            raise OqaError("Stop or finish the OQA session before rerunning")
        if failed_only:
            if targets:
                raise OqaError("Choose failed cases or explicit case IDs")
            targets = {case["id"] for case in self._runnable_cases(sid) if case["verdict"] in {"FAIL", "BLOCKED"}}
        args = self._runner_args(sid, scripts, targets, parallel, headed)
        # Use the same public store mutation and replay lock as the OQA dashboard.
        with replay.idle_session(sid):
            original = {cid: store.case(sid, cid) for cid in targets}
            for cid in targets:
                store.update_case(sid, cid, status="QUEUED", verdict=None)
            try:
                return self._spawn(args, log_path)
            except (OSError, OqaError):
                for cid, case in original.items():
                    store.update_case(sid, cid, status=case["status"], verdict=case["verdict"])
                raise

    def triage(self, sid: str, case_id: str, classification: str, note: str, bd_ref: str = "") -> bool:
        self._session(sid)
        complete = batch.settle_triage(sid, case_id, classification, note, bd_ref)
        if complete:
            batch.finish_if_ready(sid)
        return complete

    def review_pass(self, sid: str, case_id: str, action: str, reason: str = "") -> bool:
        self._session(sid)
        complete = batch.settle_review(sid, case_id, action, reason)
        if complete:
            batch.finish_if_ready(sid)
        return complete

    def write_report(self, sid: str, path: Path) -> Path:
        self._session(sid)
        file = self._output(path, ".xlsx")
        file.parent.mkdir(parents=True, exist_ok=True)
        result = report.write(sid, out=file)
        store.advance_if_idle(sid, "REPORT", "DONE")
        return result

    def events_after(self, sid: str, cursor: int = 0) -> list[dict]:
        self._session(sid)
        if cursor < 0:
            raise OqaError("Invalid OQA event cursor")
        return store.events(sid, after=cursor)
