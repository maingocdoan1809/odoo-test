import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile


def test_skill_archive_runs_outside_the_checkout_with_existing_python(tmp_path):
    root = Path(__file__).resolve().parents[1]
    target = tmp_path / "skill.zip"
    subprocess.run([sys.executable, str(root / "bin/package_skill.py"), "--output", str(target)], check=True)
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        assert "odoo-test/oqa/web/index.html" in archive.namelist()
        assert "odoo-test/oqa/ui/screen.js" in archive.namelist()
        assert "odoo-test/oqa/agents/prompts/api.md" in archive.namelist()
        assert "odoo-test/oqa/ui/fixtures/fixture.docx" in archive.namelist()
        assert not any("__pycache__" in name for name in archive.namelist())
        archive.extractall(tmp_path)
    skill = tmp_path / "odoo-test"
    assert (skill / "skills" / "odoo-test" / "SKILL.md").read_text(encoding="utf-8").startswith("---\nname: odoo-test\n")
    assert (skill / "plugin.json").is_file() and (skill / "hooks.json").is_file()
    home = tmp_path / "existing-home"
    env = {**os.environ, "OQA_HOME": str(home), "OQA_USE_SYSTEM_PYTHON": "1", "PYTHONPATH": ""}
    if os.name == "nt":
        command = ["cmd.exe", "/d", "/c", "odoo-test\\bin\\oqa.cmd", "--help"]
    else:
        command = ["sh", str(skill / "bin/oqa"), "--help"]
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert result.returncode == 0, result.stderr
    assert "dashboard" in result.stdout
    assert not (home / "venv").exists()
