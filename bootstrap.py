"""Start oqa with its own virtual environment. Standard library only: runs on whatever Python the launcher found (3.10+).
Creates <home>/venv (copies, not symlinks: works from Microsoft Store Python), installs the packages once, then runs `python -m oqa ...`."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGES = ["playwright>=1.45", "openpyxl>=3.1", "pillow>=10"]


def home():
    return Path(os.environ.get("OQA_HOME") or Path.home() / ".odoo-test-v2")


def venv_python():
    v = home() / "venv"
    return v / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def works(py):
    try:
        out = subprocess.run([str(py), "-c", "import sys; print(sys.version_info[:2] >= (3, 10))"], capture_output=True, text=True, timeout=30)
        return out.stdout.strip() == "True"
    except (OSError, subprocess.TimeoutExpired):
        return False


def ensure():
    py = venv_python()
    marker = home() / "venv" / ".oqa-ready"
    if py.is_file() and marker.is_file() and works(py):
        return py
    if sys.version_info < (3, 10):
        sys.exit(f"oqa needs Python 3.10 or newer; this is {sys.version.split()[0]} ({sys.executable}).")
    print("oqa: preparing its environment (first run, about 1-3 minutes)...", file=sys.stderr)
    home().mkdir(parents=True, exist_ok=True)
    subprocess.check_call([sys.executable, "-m", "venv", "--copies", "--clear", str(home() / "venv")])
    if not works(py):
        sys.exit(f"The virtual environment at {home() / 'venv'} does not start. Run: oqa doctor")
    env = {**os.environ, "PYTHONUTF8": "1"}
    subprocess.check_call([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", *PACKAGES], env=env)
    r = subprocess.run([str(py), "-m", "playwright", "install", "chromium"], env=env)
    if r.returncode != 0:
        print("oqa: Chromium could not be downloaded (proxy or offline?). oqa will use Edge or Chrome if installed. "
              "Set HTTPS_PROXY or PLAYWRIGHT_DOWNLOAD_HOST and run: oqa doctor --fix", file=sys.stderr)
    marker.write_text("ok", encoding="utf-8")
    return py


def main():
    py = sys.executable if os.environ.get("OQA_USE_SYSTEM_PYTHON") == "1" else ensure()
    launcher = HERE / "bin" / ("oqa.cmd" if os.name == "nt" else "oqa")
    env = {**os.environ, "OQA_LAUNCHER": os.environ.get("OQA_LAUNCHER") or (str(launcher) if launcher.is_file() else ""),
           "PYTHONUTF8": "1", "PYTHONSAFEPATH": "1",
           "PYTHONPATH": str(HERE) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    sys.exit(subprocess.call([str(py), "-m", "oqa", *sys.argv[1:]], env=env, cwd=os.getcwd()))


if __name__ == "__main__":
    main()
