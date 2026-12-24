"""oqa init: make `~/.odoo-test`, its Python environment and the `oqa` launcher on PATH. Standard library only.

Safe to run again: what exists is reported, only what is missing is made. `--fix` rebuilds a broken environment.
"""
import subprocess
import sys
from pathlib import Path

from .. import __version__, home
from ..errors import MISSING, OqaError
from .output import emit, status_line
from .launcher import ensure_on_path, write_launchers

PACKAGES = ["playwright>=1.45", "openpyxl>=3.1", "pydantic>=2", "pillow>=10", "tzdata"]
PLUGIN = Path(__file__).resolve().parents[2]


def add_parser(sub):
    parser = sub.add_parser("init", help="create ~/.odoo-test, the Python environment and the PATH entry")
    parser.add_argument("--fix", action="store_true", help="rebuild what is broken")
    parser.set_defaults(run=run)


def venv_works(python, runner=subprocess.run):
    try:
        done = runner([str(python), "-c", "import playwright, openpyxl, pydantic, PIL"],
                              capture_output=True, timeout=60)
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def run(args, runner=subprocess.run):
    results = []

    def record(name, ok, detail, created=False):
        results.append({"name": name, "ok": ok, "detail": detail, "created": created})

    if sys.version_info < (3, 10):
        raise OqaError(f"oqa needs Python 3.10 or newer; this is {sys.version.split()[0]}. "
                       "Install a newer Python, open a new terminal and run: oqa init", MISSING)
    record("python", True, f"{sys.version.split()[0]} at {sys.executable}")

    base = home.root()
    existed = base.is_dir()
    base.mkdir(parents=True, exist_ok=True)
    home.write_json(base / "config.json", {"version": __version__, "plugin": str(PLUGIN)})
    record("home", True, str(base), created=not existed)

    python = home.venv_python()
    if python.is_file() and venv_works(python, runner) and not args.fix:
        record("venv", True, str(python.parent.parent))
    else:
        rebuilt = python.is_file()
        runner([sys.executable, "-m", "venv", "--copies", "--clear", str(base / "venv")], check=True)
        runner([str(python), "-m", "pip", "install", "--disable-pip-version-check", "-q", *PACKAGES], check=True)
        record("venv", venv_works(python, runner), str(python.parent.parent), created=True)
        if rebuilt:
            results[-1]["detail"] += " (rebuilt)"
    if runner([str(python), "-c", "import tzdata"], capture_output=True).returncode:          # new in 3.5.13, and Windows has no time zones without it
        runner([str(python), "-m", "pip", "install", "--disable-pip-version-check", "-q", "tzdata"], check=False)

    browser = runner([str(python), "-m", "playwright", "install", "chromium"], capture_output=True, text=True)
    record("chromium", browser.returncode == 0,
           "installed" if browser.returncode == 0 else
           "download failed: set HTTPS_PROXY or PLAYWRIGHT_DOWNLOAD_HOST and run: oqa init --fix")

    bin_dir = write_launchers(base, python, PLUGIN)
    added = ensure_on_path(bin_dir)
    record("path", True, f"{bin_dir}" + (" (added; open a new terminal to use it)" if added else ""), created=added)

    ok = all(item["ok"] for item in results)
    emit(args, {"ok": ok, "checks": results},
         [status_line(i["ok"], i["name"], i["detail"] + ("" if not i["created"] or i["name"] == "path" else " (created)")) for i in results])
    return 0 if ok else MISSING
