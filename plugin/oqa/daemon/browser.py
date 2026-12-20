"""All Playwright calls, including teardown, stay on the owner thread."""
from contextlib import suppress
from contextvars import Context
from types import SimpleNamespace
from uuid import uuid4

from . import error
from .platform import directory


def success(**data):
    return {"ok": True, "exit_code": 0, "data": data}


def approved_plan(sid, cid, ws, env, profile):
    from .. import analyze, store
    from ..runner import plan_of
    analyze.require_confirmed(sid)
    session = store.session(sid)
    case = store.case(sid, cid)
    cfg = session["data"]
    if not case or not case["selected"] or session["ws"] != ws or cfg.get("env", "main") != env:
        raise ValueError("Case is not selected for this workspace and environment")
    if ((case["analysis"] or {}).get("profile") or cfg.get("profile") or "admin") != profile:
        raise ValueError("Approved profile differs")
    return cfg["confirmed"], plan_of(case)


class Browsers:
    def __init__(self):
        self.sessions = {}
        self.pw = self.browser = None
        self.headed = False

    def close(self, name):
        live = self.sessions.pop(name, None)
        if live:
            with suppress(Exception):
                live.context.close()

    def stop(self):
        for name in list(self.sessions):
            self.close(name)
        if self.browser:
            with suppress(Exception):
                self.browser.close()
        if self.pw:
            self.pw.stop()

    def create(self, name, args, local):
        from playwright.sync_api import sync_playwright
        from .. import workspace
        from ..run.case import launch, Rpc
        from ..ui import vocab
        from ..ui.session import Odoo, VIEWPORT
        from ..ui.data import Data

        ws = args.get("ws") or args.get("workspace")
        if not ws:
            raise ValueError("open needs a workspace")
        env = args.get("env") or "main"
        profile = args.get("profile") or "admin"
        sid, cid = args.get("oqa_session_id"), args.get("case_id")
        binding = None
        plan = {}
        if sid or cid:
            if not sid or not cid:
                raise ValueError("Provide both oqa_session_id and case_id")
            digest, plan = approved_plan(sid, cid, ws, env, profile)
            binding = (sid, cid, digest)
        config = workspace.load(ws)
        settings = workspace.env(config, env)
        login, password = workspace.credentials(config, env, profile)
        if not self.pw:
            self.pw = sync_playwright().start()
        headed = bool(args.get("headed"))
        if self.browser and not self.browser.is_connected():
            self.sessions.clear()
            self.browser = None
        if self.browser and self.headed != headed:
            if self.sessions:
                raise ValueError("Close all sessions before changing headed mode")
            self.browser.close()
            self.browser = None
        if not self.browser:
            self.browser = launch(self.pw, not headed)
            self.headed = headed
        ctx = self.browser.new_context(viewport=VIEWPORT, ignore_https_errors=True)
        try:
            rpc = Rpc(settings["url"], settings["db"], browser_request=ctx.request)
            rpc.login(login, password)
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.goto(settings["url"] + "/web", wait_until="domcontentloaded", timeout=45000)
            instance = uuid4().hex
            out = directory() / "sessions" / instance
            out.mkdir(parents=True)
            vocab.configure(config.get("ui_vocab"))
            o = Odoo(page, rpc, evidence_dir=out / "evidence", case=cid or name,
                     under_test=plan.get("under_test") or [], plan=plan,
                     setup_allowed=plan.get("setup_allowed") or [])
            o.ui_vocab = config.get("ui_vocab")
            o.profile, o.ws, o.env_name = profile, ws, env
            data = Data(o, prefix=config.get("test_prefix", "AUTO_TEST_"), case=name,
                        run_id=instance, work_dir=out)
            live = SimpleNamespace(binding=binding, name=name, ws=ws, env=env, profile=profile, instance=instance,
                                   context=ctx, page=page, rpc=rpc, o=o, data=data, out=out,
                                   local=local, vocab=config.get("ui_vocab"), dispatcher=None)
            self.sessions[name] = live
            return live
        except BaseException:
            ctx.close()
            raise

    @staticmethod
    def dispatch(live, request):
        from ..cli_commands import Dispatcher
        from ..ui import vocab
        from ..odoo import meta
        vocab.configure(live.vocab)
        action = request["args"].get("action") if request["command"] == "open" else None
        if isinstance(action, str) and not action.startswith(("/", "http://", "https://")):
            if action not in live.o.screens:
                live.o.screens[action] = meta.screen(live.rpc, action)
        if not live.dispatcher:
            live.dispatcher = Dispatcher(live.o, live.data)
        if request["command"] == "hybrid":
            from ..hybrid.service import handle
            return handle(live, request["args"])
        return live.dispatcher.execute(request)

    def handle(self, request):
        name, cmd, args = request["session"], request["command"], request["args"]
        if cmd == "sessions":
            return success(sessions=sorted(self.sessions))
        if cmd == "close":
            names = list(self.sessions) if args.get("all") else [name]
            for key in names:
                self.close(key)
            return success(closed=names)
        live = self.sessions.get(name)
        if name.startswith("hybrid-") and (cmd not in {"open", "hybrid"} or (cmd == "open" and any(
                k in args for k in ("action", "xmlid", "target", "url")))):
            return error("BLOCKED", "Use the hybrid controller for this browser")
        if live and (live.page.is_closed() or not self.browser.is_connected()):
            self.close(name)
            return error("SESSION_LOST", "Reopen this session and refresh the snapshot")
        if not live:
            if cmd != "open":
                return error("SESSION_NOT_FOUND", "Use open first")
            local = Context()
            live = local.run(self.create, name, args, local)
        if cmd == "open":
            if (args.get("oqa_session_id") or args.get("case_id")) and (
                    not live.binding or live.binding[:2] != (args.get("oqa_session_id"), args.get("case_id"))):
                return error("SESSION_CONFLICT", "Close the session before switching approved cases")
            if any(value and value != getattr(live, key) for key, value in [
                    ("ws", args.get("ws") or args.get("workspace")), ("env", args.get("env")),
                    ("profile", args.get("profile"))]):
                return error("SESSION_CONFLICT", "Close the session before switching credentials")
            if not any(args.get(k) for k in ("action", "xmlid", "target", "url")):
                return success(session=name, instance=live.instance)
            request = dict(request, args={k: v for k, v in args.items()
                                          if k not in ("oqa_session_id", "case_id")})
        if live.binding and cmd in ("data", "data.create"):
            sid, cid, digest = live.binding
            current, _ = approved_plan(sid, cid, live.ws, live.env, live.profile)
            if current != digest:
                return error("STALE_APPROVAL", "Reopen with the current approved plan")
        return live.local.run(self.dispatch, live, request)
