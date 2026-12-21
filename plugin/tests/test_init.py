import json
import subprocess

from oqa import home
from oqa.cli import main
from oqa.commands import init


class FakeRunner:
    """Stands in for subprocess.run: records calls and 'creates' the venv Python."""

    def __init__(self, healthy=True):
        self.calls = []
        self.healthy = healthy

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        if "venv" in command:
            python = home.venv_python()
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("")
        code = 0 if self.healthy or "-c" not in command else 1
        return subprocess.CompletedProcess(command, code, "", "")


def run_init(fix=False, runner=None):
    class Args:
        json = True
    Args.fix = fix
    return init.run(Args, runner or FakeRunner())


def test_first_run_creates_home_venv_and_launchers(capsys):
    runner = FakeRunner()
    assert run_init(runner=runner) == 0
    base = home.root()
    assert json.loads((base / "config.json").read_text())["version"]
    assert (base / "bin" / "oqa").is_file() and (base / "bin" / "oqa.cmd").is_file()
    assert any("venv" in call for call in runner.calls)
    report = json.loads(capsys.readouterr().out)
    assert [c["name"] for c in report["checks"]] == ["python", "home", "venv", "chromium", "path"]
    assert report["checks"][1]["created"] is True


def test_second_run_only_reports(capsys):
    run_init()
    capsys.readouterr()
    runner = FakeRunner()
    assert run_init(runner=runner) == 0
    assert not any("venv" in call for call in runner.calls)
    assert json.loads(capsys.readouterr().out)["checks"][1]["created"] is False


def test_fix_rebuilds_the_venv():
    run_init()
    runner = FakeRunner()
    run_init(fix=True, runner=runner)
    assert any("venv" in call for call in runner.calls)


def test_a_broken_venv_is_reported_not_hidden(capsys):
    assert run_init(runner=FakeRunner(healthy=False)) == 3
    assert not json.loads(capsys.readouterr().out)["ok"]


def test_launcher_runs_the_venv_python_on_the_plugin():
    run_init()
    sh = (home.root() / "bin" / "oqa").read_text()
    assert str(home.venv_python()) in sh and str(init.PLUGIN) in sh


def test_cli_rejects_unknown_command():
    import pytest
    with pytest.raises(SystemExit) as error:
        main(["nope"])
    assert error.value.code == 2


def test_init_loads_without_the_packages_the_other_commands_need():
    """`oqa init` runs on a bare Python: it must not import openpyxl, pydantic or playwright."""
    import subprocess
    import sys
    code = ("import sys\nfor name in ('openpyxl', 'pydantic', 'playwright', 'PIL'):\n    sys.modules[name] = None\n"
            "from oqa.cli import build_parser\nbuild_parser('init')\nprint('ok')")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**__import__('os').environ, "PYTHONPATH": str(init.PLUGIN)})
    assert done.stdout.strip() == "ok", done.stderr
