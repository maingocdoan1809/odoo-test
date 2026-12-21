"""Start oqa. Standard library only: it runs on whatever Python 3.10+ the launcher found.

`init` runs here, on that Python, because it builds the virtual environment.
Every other command runs inside `<home>/venv`, which `init` made.
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def venv_python():
    home = Path(os.environ.get("ODOO_TEST_HOME") or Path.home() / ".odoo-test")
    return home / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main():
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONSAFEPATH": "1",
           "PYTHONPATH": str(HERE) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    python = venv_python()
    if sys.argv[1:2] != ["init"] and python.is_file():
        sys.exit(subprocess.call([str(python), "-m", "oqa", *sys.argv[1:]], env=env))
    if sys.version_info < (3, 10):
        sys.exit(f"oqa needs Python 3.10 or newer; this is {sys.version.split()[0]}.")
    if sys.argv[1:2] != ["init"]:
        sys.exit("oqa is not initialised. Run: oqa init")
    sys.exit(subprocess.call([sys.executable, "-m", "oqa", *sys.argv[1:]], env=env))


if __name__ == "__main__":
    main()
