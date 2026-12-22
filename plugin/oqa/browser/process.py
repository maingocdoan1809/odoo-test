"""Start `python -m oqa...` as another process, with the interpreter and environment oqa needs."""
import os
import subprocess
import sys
from pathlib import Path

from .. import home

PLUGIN = Path(__file__).resolve().parents[2]


def python() -> str:
    venv = home.venv_python()
    return str(venv) if venv.is_file() else sys.executable


def module_env() -> dict:
    return {**os.environ, "PYTHONPATH": os.pathsep.join([str(PLUGIN), os.environ.get("PYTHONPATH", "")]), "PYTHONUTF8": "1"}


def spawn_detached(module, *args, log) -> subprocess.Popen:
    """Run `module` in the background, writing to the open file `log`. It outlives this process."""
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS if os.name == "nt" else 0
    return subprocess.Popen([python(), "-m", module, *args], env=module_env(), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                            creationflags=flags, start_new_session=os.name != "nt")
