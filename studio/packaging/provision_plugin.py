"""Select the bundled plugin and its runtime for Studio-managed CLI processes."""

import json
import os
from pathlib import Path
import sys


def configure(bundle: Path) -> None:
    bundle = bundle.resolve()
    plugin = bundle / "plugin"
    manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8-sig"))
    if manifest.get("name") != "odoo-test" or not (plugin / "skills" / "odoo-test" / "SKILL.md").is_file():
        raise RuntimeError("The bundle does not contain a valid OQA plugin")
    if not (plugin / "oqa" / "__init__.py").is_file() or not Path(sys.executable).resolve().is_relative_to(bundle / "runtime"):
        raise RuntimeError("Run Studio with its bundled Python and OQA engine")
    os.environ.update({
        "OQA_STUDIO_PLUGIN_DIR": str(plugin),
        "OQA_STUDIO_OQA_ROOT": str(plugin),
        "OQA_STUDIO_WEB_DIST": str(bundle / "studio" / "web" / "dist"),
        "OQA_USE_SYSTEM_PYTHON": "1",
        "OQA_PYTHON_EXE": sys.executable,
        "PLAYWRIGHT_BROWSERS_PATH": str(bundle / "browsers"),
    })
    os.environ["PATH"] = os.pathsep.join((str(plugin / "bin"), str(bundle / "runtime"), os.environ.get("PATH", "")))


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    configure(root)
    sys.path.insert(0, str(root / "studio" / "backend"))
    from run import main as run_studio

    run_studio()


if __name__ == "__main__":
    main()
