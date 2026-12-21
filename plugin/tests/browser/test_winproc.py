import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from oqa import paths


@pytest.mark.skipif(os.name != "nt", reason="requires Windows cmd")
def test_windows_launcher_propagates_the_bootstrap_exit_code(tmp_path):
    source = Path(__file__).resolve().parents[2] / "bin" / "oqa.cmd"
    launcher = tmp_path / "bin" / "oqa.cmd"
    launcher.parent.mkdir()
    launcher.write_bytes(source.read_bytes())
    (tmp_path / "bootstrap.py").write_text("raise SystemExit(23)\n", encoding="utf-8")
    run = subprocess.run(["cmd.exe", "/d", "/c", "bin\\oqa.cmd"], cwd=tmp_path, capture_output=True, timeout=20)
    assert run.returncode == 23, run.stderr.decode(errors="replace")


def test_kill_tree_reaches_grandchild():
    code = """
import subprocess, sys
child = subprocess.Popen(
    [sys.executable, "-c", "from threading import Event; print('ready', flush=True); Event().wait(15)"],
)
child.wait()
"""
    with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, **paths.popen_group()) as parent:
        with ThreadPoolExecutor(1) as pool:
            ready = pool.submit(parent.stdout.readline)
            try:
                assert ready.result(timeout=10) == b"ready" + os.linesep.encode()
            finally:
                paths.kill_tree(parent)
            assert parent.wait(timeout=10) is not None
            assert pool.submit(parent.stdout.read).result(timeout=5) == b""
