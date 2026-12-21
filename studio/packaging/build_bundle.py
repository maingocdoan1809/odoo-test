"""Assemble the portable Windows Studio with embedded Python and Chromium."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
PYTHON_VERSION = "3.12.10"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
PACKAGES = (
    "fastapi>=0.135,<1", "uvicorn[standard]>=0.34,<1", "pydantic>=2.11,<3",
    "python-multipart>=0.0.22,<1", "openpyxl>=3.1,<4", "Pillow>=10,<13", "playwright>=1.50,<2",
    "claude-agent-sdk==0.2.200", "openai-codex==0.179.0", "agent-client-protocol==1.1.0",
)
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "tests", ".pytest_cache", "temp")
STARTUP = '@echo off\r\n"%~dp0runtime\\python.exe" "%~dp0studio\\packaging\\provision_plugin.py" --open %*\r\n'


def _fetch_python(file: Path) -> None:
    with urlopen(PYTHON_URL, timeout=60) as response, file.open("wb") as target:
        shutil.copyfileobj(response, target)


def _extract_python(archive: Path, runtime: Path) -> Path:
    with ZipFile(archive) as incoming:
        for member in incoming.infolist():
            if not (runtime / member.filename).resolve().is_relative_to(runtime):
                raise ValueError("Invalid path in embedded Python archive")
        incoming.extractall(runtime)
    python = runtime / "python.exe"
    if not python.is_file() or not (runtime / "python312.zip").is_file():
        raise ValueError("Expected a Windows Python 3.12 embeddable archive")
    (runtime / "python312._pth").write_text("python312.zip\n.\nLib/site-packages\n..\\plugin\n../studio/backend\nimport site\n",
                                             encoding="ascii")
    return python


def _has_matching_chromium(python: Path, browsers: Path) -> bool:
    code = (
        "from pathlib import Path; from playwright.sync_api import sync_playwright; "
        "p = sync_playwright().start(); "
        "ok = Path(p.chromium.executable_path).is_file(); "
        "p.stop(); raise SystemExit(0 if ok else 1)"
    )
    return subprocess.run([str(python), "-c", code],
                          env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(browsers)},
                          check=False).returncode == 0


def _install(python: Path, site_packages: Path, browsers: Path, wheelhouse: Path | None,
             browsers_dir: Path | None = None) -> None:
    pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--only-binary=:all:",
           "--target", str(site_packages)]
    if wheelhouse:
        pip += ["--no-index", "--find-links", str(wheelhouse)]
    subprocess.run([*pip, *PACKAGES], check=True)
    if browsers_dir is not None:
        browsers.mkdir(parents=True, exist_ok=True)
        for pattern in ("chromium-*", "chromium_headless_shell-*", "ffmpeg-*", "winldd-*"):
            for entry in browsers_dir.glob(pattern):
                if entry.is_dir():
                    shutil.copytree(entry, browsers / entry.name, dirs_exist_ok=True)
    if not _has_matching_chromium(python, browsers):
        subprocess.run([str(python), "-m", "playwright", "install", "chromium"],
                       env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": str(browsers)}, check=True)
    if not _has_matching_chromium(python, browsers):
        raise RuntimeError("Playwright did not install a matching Chromium executable into the bundle")


def _copy_sources(bundle: Path) -> None:
    plugin = ROOT / "plugin"
    backend = ROOT / "studio" / "backend"
    web = ROOT / "studio" / "web" / "dist"
    if not (plugin / "plugin.json").is_file() or not (web / "index.html").is_file():
        raise FileNotFoundError("A plugin/ tree and a built studio/web/dist are required")
    shutil.copytree(plugin, bundle / "plugin", ignore=IGNORE)
    shutil.copytree(backend, bundle / "studio" / "backend", ignore=IGNORE)
    shutil.copytree(web, bundle / "studio" / "web" / "dist", ignore=IGNORE)
    packaging = bundle / "studio" / "packaging"
    packaging.mkdir()
    shutil.copy2(Path(__file__).with_name("provision_plugin.py"), packaging)
    (bundle / "Start OQA Studio.cmd").write_bytes(STARTUP.encode("ascii"))


def build(output: Path, *, python_zip: Path | None = None, wheelhouse: Path | None = None,
          browsers_dir: Path | None = None) -> None:
    if os.name != "nt" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise RuntimeError("Build the Windows x64 bundle with Windows x64 Python 3.12")
    output = output.resolve()
    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".oqa-build-", dir=output.parent) as temporary:
        scratch = Path(temporary).resolve()
        bundle = scratch / "bundle"
        if scratch.parent != output.parent or not bundle.resolve().is_relative_to(scratch):
            raise RuntimeError("Unexpected bundle staging directory")
        bundle.mkdir()
        _copy_sources(bundle)
        archive = python_zip
        if archive is None:
            archive = scratch / "python.zip"
            _fetch_python(archive)
        runtime = bundle / "runtime"
        python = _extract_python(archive, runtime)
        _install(python, runtime / "Lib" / "site-packages", bundle / "browsers", wheelhouse, browsers_dir)
        subprocess.run([str(python), "-c", "import fastapi, sqlite3, playwright, openpyxl, PIL, oqa"], check=True)
        bundle.rename(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--python-zip", type=Path)
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--browsers-dir", type=Path)
    args = parser.parse_args()
    build(args.output, python_zip=args.python_zip, wheelhouse=args.wheelhouse, browsers_dir=args.browsers_dir)


if __name__ == "__main__":
    main()
