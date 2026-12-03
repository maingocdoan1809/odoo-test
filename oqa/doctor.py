"""Check the environment and fix what can be fixed. Every failure says the one command that fixes it."""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from . import paths, workspace


def _line(ok, what, detail=""):
    print(f"{'OK  ' if ok else 'FAIL'} {what}" + (f": {detail}" if detail else ""))
    return ok


def run(fix=False, ws=None):
    ok = True
    ok &= _line(sys.version_info >= (3, 10), "Python", f"{sys.version.split()[0]} at {sys.executable}")
    if "windowsapps" in sys.executable.lower():
        _line(True, "Microsoft Store Python", f"supported; oqa keeps its files in {paths.home()} (outside AppData)")
    _line(True, "Home", str(paths.home()))
    enc = sys.stdout.encoding or ""
    ok &= _line(enc.lower().replace("-", "") == "utf8", "UTF-8 console", enc)
    for mod in ("playwright", "openpyxl", "PIL"):
        try:
            __import__(mod)
            _line(True, f"package {mod}")
        except ImportError:
            ok = False
            _line(False, f"package {mod}", "run: oqa doctor --fix")
            if fix:
                subprocess.call([sys.executable, "-m", "pip", "install", "-q", {"PIL": "pillow"}.get(mod, mod)])
    browser = _browser()
    if not browser and fix:
        subprocess.call([sys.executable, "-m", "playwright", "install", "chromium"])
        browser = _browser()
    ok &= _line(bool(browser), "Browser", browser or "none: oqa doctor --fix (or set HTTPS_PROXY / PLAYWRIGHT_DOWNLOAD_HOST); Edge or Chrome also works")
    if "microsoft" in platform.release().lower() and browser == "chromium":
        _line(True, "WSL", "dashboard opens in the Windows browser; if Chromium misses system libraries: sudo npx playwright install-deps chromium")
    from .agents import host
    have = host.available()
    ok &= _line(bool(have), "AI CLI", ", ".join(have) or "none: install claude, codex or copilot and sign in")
    try:
        _line(True, "AI host used", host.pick_host())
    except Exception as e:
        _line(False, "AI host used", str(e))
    cpu = os.cpu_count() or 2
    _line(True, "Workers suggested", f"{max(1, min(6, cpu // 2))} (CPU {cpu})")
    for name in ([ws] if ws else workspace.names()):
        from .odoo.rpc import Odoo
        try:
            w = workspace.load(name)
            for env_name in w["envs"]:
                e = workspace.env(w, env_name)
                for prof in w["profiles"]:
                    try:
                        login, pw = workspace.credentials(w, env_name, prof)
                        o = Odoo(e["url"], e["db"]).login(login, pw)
                        _line(True, f"Odoo {name}/{env_name}/{prof}", f"{o.server_version()} db {o.db}")
                    except Exception as err:
                        ok = False
                        _line(False, f"Odoo {name}/{env_name}/{prof}", str(err))
        except Exception as err:
            ok = False
            _line(False, f"Workspace {name}", str(err))
    return ok


def _browser():
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for channel in (None, "msedge", "chrome"):
                try:
                    b = pw.chromium.launch(channel=channel) if channel else pw.chromium.launch()
                    b.close()
                    return channel or "chromium"
                except Exception:
                    continue
    except Exception:
        return None
    return None


def which(name):
    return shutil.which(name)
