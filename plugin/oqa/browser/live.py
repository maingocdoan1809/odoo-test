"""One signed-in Odoo page: Playwright, the Odoo UI library on top of it, and the dispatcher that runs operations."""
from types import SimpleNamespace

from .. import workspace
from ..odoo.rpc import Odoo as Rpc
from ..ui import vocab
from ..ui.session import VIEWPORT, Odoo
from .chromium import fit_window, launch, maximize
from .dispatch import Dispatcher


def open_live(playwright, ws, env, profile, headed, out):
    """Log in to `ws` as `profile` and return the live session. The caller owns `playwright` and `out` (evidence goes in out/evidence)."""
    config = workspace.load(ws)
    settings = workspace.env(config, env)
    login, password = workspace.credentials(config, env, profile)
    browser = launch(playwright, not headed)
    # viewport=None still means the default 1280x720 in Playwright for Python: only no_viewport follows the window.
    context = browser.new_context(no_viewport=True, ignore_https_errors=True) if headed else browser.new_context(viewport=VIEWPORT, ignore_https_errors=True)
    try:
        rpc = Rpc(settings["url"], settings["db"], browser_request=context.request)
        rpc.login(login, password)
        page = context.new_page()
        page.set_default_timeout(10000)
        page.goto(settings["url"] + "/web", wait_until="domcontentloaded", timeout=45000)
        if headed:
            maximize(page)
            fit_window(page)
        vocab.configure(config.get("ui_vocab"))
        o = Odoo(page, rpc, evidence_dir=out / "evidence", case=ws, plan={})
        o.ui_vocab = config.get("ui_vocab")
        o.profile, o.ws, o.env_name = profile, ws, env
        return SimpleNamespace(browser=browser, context=context, page=page, rpc=rpc, o=o, dispatcher=Dispatcher(o),
                               ws=ws, env=env, profile=profile, vocab=config.get("ui_vocab"))
    except BaseException:
        context.close()
        browser.close()
        raise
