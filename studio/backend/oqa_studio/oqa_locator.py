"""Locate the shared OQA package in source checkouts and Studio bundles."""

import os
from pathlib import Path
import sys


def locate_oqa_root(repository: Path | None = None) -> Path:
    override = os.environ.get("OQA_STUDIO_OQA_ROOT")
    repository = repository or Path(__file__).resolve().parents[3]
    candidates = (Path(override).expanduser(),) if override else (repository / "plugin", repository)
    for candidate in candidates:
        if (candidate / "oqa" / "__init__.py").is_file():
            return candidate.resolve()
    raise FileNotFoundError("OQA package directory is missing from the Studio installation")


def activate_oqa() -> Path:
    root = locate_oqa_root()
    sys.path.insert(0, str(root))
    return root
