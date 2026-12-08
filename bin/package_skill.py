"""Build a self-contained odoo-test skill archive from the current checkout."""

import argparse
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ENTRY_POINTS = (
    "plugin.json",
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
    "hooks.json",
    "SKILL.md",
    "skills/odoo-test/SKILL.md",
    "COORDINATOR.md",
    "bootstrap.py",
    "bin/oqa",
    "bin/oqa.cmd",
    "agents/oqa-case.md",
    "agents/oqa-advisor.md",
    "agents/oqa-reviewer.md",
    ".claude/agents/oqa-case.md",
    ".claude/agents/oqa-advisor.md",
    ".claude/agents/oqa-reviewer.md",
)
RUNTIME_TYPES = {".py", ".md", ".html", ".js", ".docx", ".csv"}


def build(output: Path):
    sources = [ROOT / name for name in ENTRY_POINTS]
    sources.extend(path for path in (ROOT / "oqa").rglob("*") if path.is_file() and path.suffix in RUNTIME_TYPES)
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for source in sorted(sources):
            relative = source.relative_to(ROOT).as_posix()
            entry = zipfile.ZipInfo(f"odoo-test/{relative}")
            entry.create_system = 3
            entry.external_attr = (0o100755 if relative == "bin/oqa" else 0o100644) << 16
            archive.writestr(entry, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "temp" / "dist" / "odoo-test-skill.zip")
    args = parser.parse_args()
    build(args.output)
    print(args.output.resolve())
