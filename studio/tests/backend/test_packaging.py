"""Tests for the two-folder repo layout (plugin/ + studio/) and self-contained Windows bundle."""

import json
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

from oqa_studio import oqa_locator

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "studio" / "packaging"))
import build_bundle  # noqa: E402
import provision_plugin  # noqa: E402


def test_plugin_directory_is_standalone_for_claude_agy_and_codex():
    plugin = ROOT / "plugin"
    assert (plugin / "plugin.json").is_file()
    assert (plugin / ".claude-plugin" / "plugin.json").is_file()
    assert (plugin / ".claude-plugin" / "marketplace.json").is_file()
    assert (plugin / ".codex-plugin" / "plugin.json").is_file()
    assert (plugin / ".agents" / "plugins" / "marketplace.json").is_file()
    assert (plugin / "hooks.json").is_file()
    assert (plugin / "hooks" / "hooks.json").is_file()
    assert (plugin / "skills" / "odoo-test" / "SKILL.md").is_file()
    assert (plugin / "bin" / "oqa.cmd").is_file()
    assert (plugin / "bootstrap.py").is_file()
    assert (plugin / "oqa" / "__init__.py").is_file()
    assert (plugin / "COORDINATOR.md").is_file()

    # Root marketplace/codex manifests point into ./plugin
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8-sig"))
    assert marketplace["plugins"][0]["source"] == "./plugin"
    codex_root = json.loads((ROOT / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8-sig"))
    assert codex_root["skills"] == "./plugin/skills/"

    # Standalone plugin manifests remain self-contained
    plugin_marketplace = json.loads((plugin / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8-sig"))
    assert plugin_marketplace["plugins"][0]["source"] == "./"
    plugin_codex = json.loads((plugin / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8-sig"))
    assert plugin_codex["skills"] == "./skills/"

    # oqa.cmd honors bundled OQA_PYTHON_EXE before scanning PATH
    cmd_text = (plugin / "bin" / "oqa.cmd").read_text(encoding="utf-8")
    assert "OQA_PYTHON_EXE" in cmd_text


def test_oqa_locator_resolves_shared_plugin_oqa(monkeypatch, tmp_path):
    monkeypatch.delenv("OQA_STUDIO_OQA_ROOT", raising=False)
    located = oqa_locator.locate_oqa_root(ROOT)
    assert located == (ROOT / "plugin").resolve()
    assert (located / "oqa" / "__init__.py").is_file()

    custom = tmp_path / "custom_oqa"
    (custom / "oqa").mkdir(parents=True)
    (custom / "oqa" / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("OQA_STUDIO_OQA_ROOT", str(custom))
    assert oqa_locator.locate_oqa_root(ROOT) == custom.resolve()


def test_provision_plugin_configures_isolated_bundle_environment(monkeypatch, tmp_path):
    bundle = tmp_path / "OQA-Studio"
    (bundle / "plugin" / "skills" / "odoo-test").mkdir(parents=True)
    (bundle / "plugin" / "oqa").mkdir(parents=True)
    (bundle / "plugin" / "bin").mkdir(parents=True)
    (bundle / "studio" / "web" / "dist").mkdir(parents=True)
    (bundle / "runtime").mkdir(parents=True)
    (bundle / "browsers").mkdir(parents=True)

    (bundle / "plugin" / "plugin.json").write_text('{"name": "odoo-test", "version": "2.8.0"}', encoding="utf-8")
    (bundle / "plugin" / "skills" / "odoo-test" / "SKILL.md").write_text("# skill", encoding="utf-8")
    (bundle / "plugin" / "oqa" / "__init__.py").write_text("", encoding="utf-8")
    fake_py = bundle / "runtime" / "python.exe"
    fake_py.write_text("", encoding="utf-8")

    # Rejects when running outside bundle/runtime
    with pytest.raises(RuntimeError, match="bundled Python"):
        provision_plugin.configure(bundle)

    monkeypatch.setattr(sys, "executable", str(fake_py))
    provision_plugin.configure(bundle)

    assert Path(provision_plugin.os.environ["OQA_STUDIO_PLUGIN_DIR"]) == (bundle / "plugin").resolve()
    assert Path(provision_plugin.os.environ["OQA_STUDIO_OQA_ROOT"]) == (bundle / "plugin").resolve()
    assert Path(provision_plugin.os.environ["OQA_STUDIO_WEB_DIST"]) == (bundle / "studio" / "web" / "dist").resolve()
    assert provision_plugin.os.environ["OQA_USE_SYSTEM_PYTHON"] == "1"
    assert Path(provision_plugin.os.environ["OQA_PYTHON_EXE"]) == fake_py
    assert Path(provision_plugin.os.environ["PLAYWRIGHT_BROWSERS_PATH"]) == (bundle / "browsers").resolve()


def test_extract_python_blocks_zip_slip_and_writes_pth(tmp_path):
    bad_zip = tmp_path / "bad.zip"
    with ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "boom")
    with pytest.raises(ValueError, match="Invalid path"):
        build_bundle._extract_python(bad_zip, tmp_path / "rt_bad")

    good_zip = tmp_path / "good.zip"
    with ZipFile(good_zip, "w") as zf:
        zf.writestr("python.exe", b"MZ")
        zf.writestr("python312.zip", b"PK")
    runtime = tmp_path / "rt_good"
    python = build_bundle._extract_python(good_zip, runtime)
    assert python == runtime / "python.exe"
    pth = (runtime / "python312._pth").read_text(encoding="ascii")
    assert "..\\plugin" in pth
    assert "../studio/backend" in pth
    assert "import site" in pth


def test_copy_sources_bundles_plugin_backend_and_built_web(tmp_path):
    target = tmp_path / "bundle"
    target.mkdir()
    build_bundle._copy_sources(target)
    assert (target / "plugin" / "oqa" / "__init__.py").is_file()
    assert (target / "plugin" / "skills" / "odoo-test" / "SKILL.md").is_file()
    assert (target / "studio" / "backend" / "run.py").is_file()
    assert (target / "studio" / "web" / "dist" / "index.html").is_file()
    assert (target / "studio" / "packaging" / "provision_plugin.py").is_file()
    assert (target / "Start OQA Studio.cmd").is_file()
    assert not (target / "plugin" / "tests").exists()


def test_seed_detected_profiles_runs_only_when_empty(tmp_path):
    from oqa_studio.app import seed_detected_profiles
    from oqa_studio.persistence.database import Database
    from oqa_studio.persistence.repositories import Repositories

    db = Database(tmp_path / "studio.db")
    db.migrate()
    repos = Repositories(db)

    fake_clis = [
        {"name": "Codex", "provider": "codex", "executable": "C:/bin/codex.exe", "policy": "auto"},
        {"name": "Claude Code", "provider": "claude", "executable": "C:/bin/claude.exe", "policy": "auto"},
    ]
    created = seed_detected_profiles(repos, detector=lambda: fake_clis)
    assert [row["provider"] for row in created] == ["codex", "claude"]
    assert all(row["policy"] == "auto" for row in created)

    # Calling again must not duplicate or overwrite existing profiles
    second = seed_detected_profiles(repos, detector=lambda: fake_clis)
    assert second == []
    assert len(repos.profiles.list(limit=10)) == 2

