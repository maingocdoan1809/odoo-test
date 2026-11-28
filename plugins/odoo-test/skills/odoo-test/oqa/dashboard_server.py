"""`oqa dashboard`: pick a session from the history and watch its cases and steps, with the picture of every step. Read-only, except the two things only
the user does: approve the strategy and answer the assistant's question."""
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from urllib.parse import quote

from . import autostart, captions, claims, conflicts, dispatch_requests, events, generalize, knowledge, knowledge_flow, live, paths, refs, regression, report, script_bundle, sitemap, view, workspace
from .localserver import LocalApp, font_faces
from .state import GateError, Session
from .store import SchemaError, read_json

PAGE = Path(__file__).with_name("web") / "dashboard.html"
SITE_MAP_SCRIPT = PAGE.with_name("site_map.js")


def _attachment(name):
    """Content-Disposition for a download. A name with accents is sent twice: an ASCII one (the extension is kept) for old clients, and the real one as RFC 5987 UTF-8,
    so a browser never has to guess the bytes of a header and drop the `.xlsx` with them."""
    ascii_name = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D")).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r"[^\w.-]+", "_", ascii_name) or "file"
    if not ascii_name.lower().endswith(Path(name).suffix.lower()):
        ascii_name += Path(name).suffix
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"

def _case_ids(body):
    cases = body.get("cases")
    return [str(c) for c in cases] if isinstance(cases, list) else []


class Dashboard(LocalApp):
    def __init__(self, select=None, timeout=4 * 3600):
        super().__init__(timeout)
        self.select = select            # (workspace, session) to open first
        self.quit = False

    def finished(self):
        return self.quit                # `oqa dashboard` of a newer skill asks an older dashboard to leave

    def page(self, query):
        boot = json.dumps({"select": list(self.select) if self.select else None}).replace("</", "<\\/")
        return PAGE.read_text(encoding="utf-8").replace("__TOKEN__", self.token).replace("__BOOT__", boot).replace("/*__FONT_FACES__*/", font_faces()).replace("/*__SITE_MAP_CSS__*/", SITE_MAP_SCRIPT.with_suffix(".css").read_text(encoding="utf-8")).replace("/*__SITE_MAP__*/", SITE_MAP_SCRIPT.read_text(encoding="utf-8"))

    def _session(self, params):
        return Session(paths.resolve_workspace(params.get("ws")), paths.check_name(params.get("id", ""), "session id"))

    def _image(self, query):
        session = self._session(query)
        root = (session.dir / "evidence").resolve()
        target = (session.dir / query.get("path", "")).resolve()
        if root not in target.parents or target.suffix.lower() not in (".png", ".jpg") or not target.is_file():
            return 404, {"error": "no such picture"}
        return 200, target.read_bytes(), "image/png" if target.suffix.lower() == ".png" else "image/jpeg"

    def _report_file(self, query):
        session = self._session(query)
        root = (session.dir / "report").resolve()
        target = (root / query.get("name", "")).resolve()
        kinds = {".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12", ".md": "text/markdown"}
        if root not in target.parents or target.suffix.lower() not in kinds or not target.is_file():
            return 404, {"error": "no such file"}
        kind = kinds[target.suffix.lower()]
        return 200, target.read_bytes(), kind, {"Content-Disposition": _attachment(target.name)}

    def _sitemap(self, query):
        """Browse the saved workspace map. No browser, credentials, or Odoo writes."""
        ws = paths.resolve_workspace(query.get("ws"))
        config = workspace.load(ws)
        lang = sitemap.output_language(query.get("lang") or config.get("language"))
        if not sitemap.file_of(ws).is_file():
            return 200, {"workspace": ws, "available": False, "language": lang}
        data = sitemap.load(ws, lang)
        base = {"workspace": ws, "available": True, "language": lang, "meta": data["meta"], "header": sitemap.header(data, lang)}
        what = query.get("what", "show")
        if what == "show":
            display = sitemap.localized(data, lang)
            parents = {e["to"]: e["from"] for e in data["edges"] if e["kind"] == "menu"}
            opens = {e["from"]: e["to"] for e in data["edges"] if e["kind"] == "opens"}
            base["menus"] = [{"key": key, "label": node["label"], "name": node["label"].rsplit(" / ", 1)[-1],
                              "parent": parents.get(key), "action": opens.get(key), "xmlid": node.get("xmlid", "")}
                             for key, node in display["nodes"].items() if node["kind"] == "menu"]
            base["graph"] = {"nodes": [{"key": key, "kind": node["kind"], "type": node.get("type", "menu"),
                                         "label": node["label"].rsplit(" / ", 1)[-1] if node["kind"] == "menu" else node["label"],
                                         "trail": node["label"], "model": node.get("model", ""), "xmlid": node.get("xmlid", ""),
                                         "buttons": len(node.get("buttons", [])), "fields": len(node.get("fields", []))}
                                        for key, node in display["nodes"].items()],
                             "edges": [{k: v for k, v in edge.items() if k in ("from", "to", "kind", "label", "name")} for edge in display["edges"]]}
            base["unresolved"] = [{"where": u["where"], "why": sitemap.unresolved_text(u, lang), "language": u.get("language", "")} for u in data["unresolved"][:30]]
            base["unresolved_count"] = len(data["unresolved"])
            return 200, base
        if what == "find":
            kind = query.get("kind", "")
            if kind not in ("", "menu", "action", "view"):
                return 400, {"error": "kind must be menu, action or view"}
            text = query.get("q", "").strip()
            display = sitemap.localized(data, lang)
            found = sitemap.find(display, text, limit=60, kind=kind, lang=lang) if text else [(key, node, "") for key, node in display["nodes"].items() if not kind or node["kind"] == kind][:60]
            base["results"] = [{"key": key, "label": node["label"], "kind": node["kind"], "reason": reason,
                                "description": sitemap.describe(key, node, lang)}
                               for key, node, reason in found]
            return 200, base
        if what == "screen":
            key = query.get("screen", "")
            if key not in data["nodes"]:
                return 404, {"error": "No such screen in this workspace's sitemap."}
            display = sitemap.localized(data, lang)
            node = display["nodes"][key]
            view_type, match = query.get("view", ""), query.get("match", "")
            base.update(key=key, label=node["label"], description=sitemap.describe(key, node, lang),
                        views=sorted({data["nodes"][v]["type"] for v in sitemap.views_of(data, key)}),
                        buttons=sitemap.text_buttons(data, key, view=view_type, match=match, lang=lang),
                        fields=sitemap.text_fields(data, key, view=view_type, match=match, required=query.get("required") == "true", lang=lang),
                        path=sitemap.text_path(data, query.get("source", ""), key, lang=lang))
            view_keys = [v for v in sitemap.views_of(display, key) if not view_type or display["nodes"][v]["type"] == view_type]
            field_keys = view_keys
            if not view_type and any(display["nodes"][v]["type"] == "form" for v in field_keys):
                field_keys = [v for v in field_keys if display["nodes"][v]["type"] == "form"]

            def matches(item):
                return not match or all(word in sitemap._search_text(item) for word in sitemap._words(match))

            buttons, fields = [], []
            outgoing = sitemap._out(display)
            for view_key in view_keys:
                view_node = display["nodes"][view_key]
                targets = {e.get("name"): e["to"] for e in outgoing.get(view_key, []) if e["kind"] == "button"}
                for button in view_node.get("buttons", []):
                    if button["type"] in sitemap.OPEN_ROW or not matches(button):
                        continue
                    target = targets.get(button["name"])
                    buttons.append({**button, "view": view_node["type"], "selector": sitemap.selector_of("button", button["name"]),
                                    "target": target, "target_label": display["nodes"][target]["label"] if target else ""})
            for view_key in field_keys:
                view_node, seen = display["nodes"][view_key], set()
                for field in view_node.get("fields", []):
                    if field["name"] in seen or not matches(field) or (query.get("required") == "true" and not field["required"]):
                        continue
                    seen.add(field["name"])
                    fields.append({**field, "view": view_node["type"], "selector": sitemap.selector_of("field", field["name"], view_node["type"])})
            found_route = sitemap.path(display, query.get("source", ""), key)
            route = found_route or []
            route_keys = ([route[0]["from"]] + [edge["to"] for edge in route]) if route else ([key] if found_route is not None else [])
            base["controls"] = {"buttons": buttons[:60], "fields": fields[:60], "buttons_total": len(buttons), "fields_total": len(fields)}
            base["route"] = [{"key": route_key, "label": display["nodes"][route_key]["label"], "kind": display["nodes"][route_key]["kind"],
                              "via": route[index - 1]["kind"] if index else "start"} for index, route_key in enumerate(route_keys)]
            base["route_edges"] = route
            base["reachable"] = found_route is not None
            return 200, base
        return 400, {"error": "what must be show, find or screen"}

    def handle(self, method, path, query, body):
        try:
            if method == "GET" and path in ("/api/sessions", "/api/session"):
                autostart.mark_viewer()                      # the open page asks these every few seconds: a tab is showing the dashboard
            if method == "GET" and path == "/api/sessions":
                return 200, {"sessions": view.list_sessions()}
            if method == "GET" and path == "/api/workspaces":
                return 200, {"workspaces": [{"name": name, "language": workspace.load(name).get("language", "en"), "has_sitemap": sitemap.file_of(name).is_file()}
                                             for name in paths.workspace_names()]}
            if method == "GET" and path == "/api/sitemap":
                return self._sitemap(query)
            if method == "GET" and path == "/api/session":
                return 200, view.session_view(self._session(query))
            if method == "GET" and path == "/api/image":
                return self._image(query)
            if method == "POST" and path == "/api/confirm":
                sha = body.get("strategy_sha")
                if not isinstance(sha, str) or not sha:
                    raise GateError("Refresh the strategy before confirming it.")
                self._session(body).confirm_current("dashboard", expected_sha=sha)
                return 200, {"ok": True}
            if method == "GET" and path == "/api/report":
                return self._report_file(query)
            if method == "GET" and path == "/api/scripts":
                session = self._session(query)
                return 200, script_bundle.build(session), "application/zip", {"Content-Disposition": _attachment("oqa-scripts.zip")}
            if method == "GET" and path == "/api/script":
                session = self._session(query)
                case = str(query.get("case", ""))
                if case not in {c["id"] for c in session.cases()["cases"]}:
                    return 404, {"error": "no such case"}
                script = live.script_file(session, case)
                if not script.is_file():
                    return 404, {"error": "no saved script"}
                if query.get("view") == "steps":
                    analysis = read_json(session.dir / "analysis.json", {}) or {}
                    item = next((row for row in analysis.get("cases", []) if row["id"] == case), {})
                    translation = captions.localized_cases(session).get(case, {})
                    steps = {step["n"]: step for step in captions.localized_steps(item.get("steps") or [], translation)}
                    blocks, problems = live.parse_script(script.read_text(encoding="utf-8"), list(steps.values()))
                    return 200, {"steps": [{**block, "action": steps[block["n"]]["action"],
                                            "expected": steps[block["n"]]["expected"]} for block in blocks],
                                 "problems": problems}
                headers = {"Content-Disposition": _attachment(f"{re.sub(r'[^A-Za-z0-9._-]+', '_', case)}.js")} if query.get("download") == "1" else {}
                return 200, script.read_bytes(), "text/javascript; charset=utf-8", headers
            if method == "GET" and path == "/api/knowledge":
                ws = paths.resolve_workspace(query.get("ws"))
                return 200, {"ws": ws, "kinds": list(knowledge.KINDS), "scopes": list(knowledge.SCOPES), "items": knowledge.everything(ws)}
            if method == "POST" and path == "/api/knowledge":
                ws = paths.resolve_workspace(body.get("ws"))
                op, scope, item_id = body.get("op"), body.get("scope") or knowledge.WORKSPACE, str(body.get("id", ""))
                item = body.get("item") if isinstance(body.get("item"), dict) else {}
                try:
                    if op == "add":
                        result = knowledge.learn(ws, item.get("screen"), item.get("kind"), item.get("fact"), item.get("tag", ""), item.get("ref") or "-", action=item.get("action"),
                                                 condition=item.get("condition"), profile=item.get("profile"), state=item.get("state"), evidence=item.get("evidence"), scope=scope)
                        return 200, {"ok": True, "result": result}
                    if op == "edit":
                        return 200, {"ok": True, **knowledge.edit(ws, scope, item_id, item, to_scope=body.get("to") or None)}
                    if op == "delete":
                        knowledge.remove(ws, scope, item_id)
                        return 200, {"ok": True}
                except knowledge.KnowledgeError as error:
                    return 200, {"error": str(error)}
                return 400, {"error": "op must be add, edit or delete"}
            if method == "POST" and path == "/api/knowledge-review":
                session = self._session(body)
                if session.state()["phase"] not in ("REPORT", "DONE"):
                    return 200, {"error": "Tổng kết knowledge chỉ có sau khi mọi case đã có kết quả."}
                try:
                    if body.get("op") == "skip":
                        knowledge_flow.skip(session)
                        return 200, {"ok": True}
                    return 200, {"ok": True, "saved": knowledge_flow.save(session, body.get("items"))}
                except knowledge.KnowledgeError as error:
                    return 200, {"error": str(error)}
            if method == "GET" and path == "/api/regression":
                return 200, regression.matrix(paths.resolve_workspace(query.get("ws")))
            if method == "GET" and path in ("/api/video", "/api/trace"):
                ws = paths.resolve_workspace(query.get("ws"))
                trace = path == "/api/trace"
                root = (paths.workspace_dir(ws) / ("traces" if trace else "videos")).resolve()
                target = Path(query.get("path", "")).resolve()
                if root not in target.parents or target.suffix.lower() != (".zip" if trace else ".webm") or not target.is_file():
                    return 404, {"error": "no such trace" if trace else "no such video"}
                if trace:
                    return 200, target.read_bytes(), "application/zip", {"Content-Disposition": _attachment(target.name)}
                return 200, target.read_bytes(), "video/webm"
            if method == "POST" and path == "/api/regress":
                video = body.get("video", "fail")
                if video not in live.VIDEO_MODES:
                    return 200, {"error": "Chế độ quay video không hợp lệ."}
                caption_language = body.get("caption_language")
                if caption_language is not None and caption_language not in captions.LANGUAGES:
                    return 200, {"error": "Ngôn ngữ chú thích Replay không hợp lệ."}
                ws = paths.resolve_workspace(body.get("ws"))
                env = workspace.for_env(workspace.load(ws), str(body.get("env", "")) or None)["env"]
                case = str(body.get("case", "")).strip()
                folder = paths.workspace_dir(ws) / "logs"
                folder.mkdir(exist_ok=True)
                entry = Path(__file__).resolve().parent.parent / "oqa.py"
                with (folder / f"regress-{env}.log").open("ab") as out:
                    subprocess.Popen([sys.executable, str(entry), "regress", "--ws", ws, "--env", env, "--reuse-browser", *(["--cases", case] if case else []),
                                      # a video you mean to watch keeps the viewing pauses so each step note can be read; otherwise the run is fast
                                      *(["--action-delay-ms", str(live.DEFAULT_ACTION_DELAY_MS), "--step-delay-ms", str(live.DEFAULT_STEP_DELAY_MS)] if video == "on" else ["--fast"]),
                                      "--video", video, *(["--caption-language", caption_language] if caption_language else []),
                                      *(["--headed"] if body.get("headed") is True else [])],
                                     stdout=out, stderr=out, stdin=subprocess.DEVNULL, start_new_session=True,
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                return 200, {"ok": True, "message": f"Đang chạy regression trên môi trường {env}: " + ("script của case này." if case else "tất cả script của workspace.")}
            if method == "POST" and path == "/api/report":
                session = self._session(body)
                built = report.build(session, workspace.load(session.ws))
                note = built["testcase_file"]["note"]
                return 200, {"ok": True, "main": built["download"], **({"note": note} if note else {})}
            if method == "POST" and path == "/api/regenerate":
                session = self._session(body)
                case = str(body.get("case", ""))
                state = session.state()
                if state["phase"] not in ("REPORT", "DONE", "EXECUTE") or (case != "all" and (not live.script_file(session, case).is_file() or (state["results"].get(case) or {}).get("status") != "PASS")):
                    return 200, {"error": "Case này chưa có script đã lưu để tạo lại (chỉ case PASS mới lưu script)."}
                if case != "all" and generalize.running(session, case):
                    return 200, {"error": "Script của case này đang được viết lại, đợi lượt hiện tại xong."}
                events.append(session.dir, "regenerate_requested", case=case, by="dashboard")
                claims.add_note(session, "user", f"Rewrite the saved script of {'every case that has one' if case == 'all' else 'case ' + case} as a generic script: oqa live regenerate {case} --brief, then give the brief to a sub-agent.", case="" if case == "all" else case)
                return 200, {"ok": True, "message": "Đã gửi yêu cầu viết lại script cho " + ("tất cả case có script" if case == "all" else "case này") + ". Agent đang điều phối sẽ giao cho sub-agent, rồi chạy lại 2 lần để kiểm. Mất vài phút."}
            if method == "POST" and path == "/api/replay":
                video = body.get("video", "off")
                if video not in live.VIDEO_MODES:
                    return 200, {"error": "Chế độ quay video không hợp lệ."}
                caption_language = body.get("caption_language")
                if caption_language is not None and caption_language not in captions.LANGUAGES:
                    return 200, {"error": "Ngôn ngữ chú thích Replay không hợp lệ."}
                fast = body.get("fast") is True
                action_delay, step_delay = live.replay_delays(body.get("action_delay_ms", live.DEFAULT_ACTION_DELAY_MS),
                                                              body.get("step_delay_ms", live.DEFAULT_STEP_DELAY_MS), fast)
                session = self._session(body)
                env = workspace.for_env(workspace.load(session.ws), str(body.get("env") or ""))["env"]
                case = str(body.get("case", ""))
                state = session.state()
                if state["phase"] not in ("REPORT", "DONE") and case not in state["results"] and case != "all":
                    return 200, {"error": "Case này chưa test xong, chưa chạy lại được."}
                if case == "all":
                    if state["phase"] not in ("REPORT", "DONE"):
                        return 200, {"error": "Phiên này chưa test xong, chưa chạy lại hàng loạt được."}
                    name = "all"
                else:
                    script = live.script_file(session, case)
                    if not script.is_file():
                        return 200, {"error": "Case này chưa có script đã lưu (chỉ case PASS mới lưu script)."}
                    name = script.stem
                log = session.dir / "logs" / f"replay-{name}.log"
                log.parent.mkdir(exist_ok=True)
                entry = Path(__file__).resolve().parent.parent / "oqa.py"
                with log.open("ab") as out:
                    subprocess.Popen([sys.executable, str(entry), "live", "replay", case, "--ws", session.ws, "--session", session.id,
                                      "--action-delay-ms", str(action_delay), "--step-delay-ms", str(step_delay), "--video", video, "--env", env,
                                      *(["--caption-language", caption_language] if caption_language else []), *(["--fast"] if fast else []),
                                      *(["--reuse-browser"] if case == "all" else [])],
                                     stdout=out, stderr=out,
                                     stdin=subprocess.DEVNULL, start_new_session=True,
                                     creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
                return 200, {"ok": True, "message": "Đang mở browser để chạy lại " + ("tất cả script của phiên này." if case == "all" else "script của case này.")}
            if method == "POST" and path == "/api/delete_session":
                session = self._session(body)
                state = session.state()
                if state["phase"] == "EXECUTE" and not state.get("stopped") and view.is_active(session):
                    return 200, {"error": "Phiên này đang chạy. Bấm Dừng trước rồi mới xoá."}
                current = paths.workspace_dir(session.ws) / "current"
                if current.exists() and current.read_text(encoding="utf-8").strip() == session.id:
                    current.unlink()
                shutil.rmtree(session.dir)
                return 200, {"ok": True}
            if method == "POST" and path == "/api/quit":
                self.quit = True
                return 200, {"ok": True}
            if method == "POST" and path == "/api/stop":
                self._session(body).stop("dashboard")
                return 200, {"ok": True}
            if method == "POST" and path == "/api/resume":
                self._session(body).resume("dashboard")
                return 200, {"ok": True}
            if method == "POST" and path == "/api/dispatch-request":
                session = self._session(body)
                entry, created = dispatch_requests.submit(session, str(body.get("case", "")))
                return 200, {"ok": True, "created": created, "request": dispatch_requests.of_case(session, str(body.get("case", "")))}
            if method == "POST" and path == "/api/select":
                result = self._session(body).select_cases(_case_ids(body), "dashboard")
                return 200, {"ok": True, **result}
            if method == "POST" and path == "/api/run_more":
                result = self._session(body).add_cases(_case_ids(body), "dashboard")
                return 200, {"ok": True, **result}
            if method == "POST" and path == "/api/hint":
                self._session(body).hint(str(body.get("case", "")), str(body.get("text", "")), "dashboard")
                return 200, {"ok": True}
            if method == "POST" and path == "/api/refs":
                session = self._session(body)
                if session.state()["phase"] == "DONE":
                    return 200, {"error": "Phiên này đã kết thúc."}
                added, failed = refs.add_many(session, str(body.get("path", "")), by="user", case=str(body.get("case", "")) or None)
                for item in added:
                    refs.announce(session, item)
                if not added:
                    return 200, {"error": "Không tìm thấy trên máy này: " + "; ".join(failed or ["(trống)"]) + ". Dán đường dẫn đầy đủ của tệp hoặc thư mục (không cần tải lên)."}
                return 200, {"ok": True, "added": [i["name"] for i in added], **({"error": "Không tìm thấy: " + "; ".join(failed)} if failed else {})}
            if method == "POST" and path == "/api/answer":
                if not str(body.get("text", "")).strip():
                    return 200, {"error": "Write the answer first."}
                self._session(body).answer(str(body["text"]).strip())
                return 200, {"ok": True}
            if method == "POST" and path == "/api/conflict":
                step = body.get("step")
                if not isinstance(step, int) or isinstance(step, bool):
                    return 200, {"error": "Thiếu số bước."}
                conflicts.decide(self._session(body), str(body.get("case", "")), step, str(body.get("choice", "")), "dashboard")
                return 200, {"ok": True}
            if method == "POST" and path == "/api/review":
                self._session(body).review_case(str(body.get("case", "")), str(body.get("text", "")),
                                               skip=body.get("skip") is True)
                return 200, {"ok": True}
        except (GateError, SchemaError, refs.RefError, paths.PathError, sitemap.SitemapError, json.JSONDecodeError, OSError) as error:
            return 200, {"error": "\n".join(error.problems) if isinstance(error, SchemaError) else str(error)}
        return 404, {"error": "not found"}
