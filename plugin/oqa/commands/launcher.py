"""The `oqa` launcher in `<home>/bin` and its place on PATH."""
import os
import re
from pathlib import Path

MARK = "# odoo-test"
SH = """#!/bin/sh
export PYTHONUTF8=1 PYTHONSAFEPATH=1
export PYTHONPATH="{plugin}${{PYTHONPATH:+:$PYTHONPATH}}"
exec "{python}" -m oqa "$@"
"""
CMD = """@echo off
set PYTHONUTF8=1
set PYTHONSAFEPATH=1
set "PYTHONPATH={plugin};%PYTHONPATH%"
"{python}" -m oqa %*
exit /b %ERRORLEVEL%
"""


def write_launchers(base: Path, python: Path, plugin: Path) -> Path:
    """Write `oqa` (sh) and `oqa.cmd` that run the venv Python on the plugin folder. Returns the bin folder."""
    bin_dir = base / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "oqa").write_text(SH.format(plugin=plugin, python=python), encoding="utf-8", newline="\n")
    (bin_dir / "oqa").chmod(0o755)
    (bin_dir / "oqa.cmd").write_text(CMD.format(plugin=plugin, python=python), encoding="utf-8", newline="\r\n")
    return bin_dir


def ensure_on_path(bin_dir: Path) -> bool:
    """Put `bin_dir` on the user's PATH for new terminals. Returns True when something changed."""
    return _windows_path(bin_dir) if os.name == "nt" else _profile_path(bin_dir)


def _profile_path(bin_dir: Path) -> bool:
    line = f'export PATH="{bin_dir}:$PATH" {MARK}'
    changed = False
    for name in (".profile", ".bashrc"):
        profile = Path.home() / name
        text = profile.read_text(encoding="utf-8") if profile.is_file() else ""
        if MARK in text:
            if line not in text:
                text = re.sub(rf"^export PATH=.* {re.escape(MARK)}$", lambda _: line, text, flags=re.M)
                profile.write_text(text, encoding="utf-8")
                changed = True
            continue
        if name == ".bashrc" and not profile.is_file():
            continue
        profile.write_text(text + ("" if text.endswith("\n") or not text else "\n") + line + "\n", encoding="utf-8")
        changed = True
    return changed


def _windows_path(bin_dir: Path) -> bool:
    import ctypes
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            current, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            current, kind = "", winreg.REG_EXPAND_SZ
        parts = [p for p in current.split(";") if p]
        if str(bin_dir).lower() in (p.lower() for p in parts):
            return False
        winreg.SetValueEx(key, "Path", 0, kind, ";".join([*parts, str(bin_dir)]))
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 5000, None)
    return True
