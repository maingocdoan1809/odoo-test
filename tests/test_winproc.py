import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from oqa import paths
from oqa.agents import host


@pytest.mark.skipif(os.name != "nt", reason="requires Windows cmd")
def test_windows_launcher_propagates_the_bootstrap_exit_code(tmp_path):
    source = Path(__file__).resolve().parents[1] / "bin" / "oqa.cmd"
    launcher = tmp_path / "bin" / "oqa.cmd"
    launcher.parent.mkdir()
    launcher.write_bytes(source.read_bytes())
    (tmp_path / "bootstrap.py").write_text("raise SystemExit(23)\n", encoding="utf-8")
    run = subprocess.run(["cmd.exe", "/d", "/c", "bin\\oqa.cmd"], cwd=tmp_path, capture_output=True, timeout=20)
    assert run.returncode == 23, run.stderr.decode(errors="replace")


def test_kill_tree_reaches_grandchild():
    code = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code], **paths.popen_group())
    time.sleep(1.5)
    paths.kill_tree(p)
    assert p.wait(timeout=10) is not None


def test_host_command_resolves_to_real_path(monkeypatch):
    monkeypatch.setattr(host.shutil, "which", lambda n: "C:/npm/" + n + ".cmd")
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 0, "ok", "")
    monkeypatch.setattr(host.subprocess, "run", fake_run)
    assert host.ask("digest", "hi", host="codex") == "ok"
    assert seen["cmd"][0].endswith(".cmd")
