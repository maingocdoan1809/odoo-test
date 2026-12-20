from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database: Path
    artifact_root: Path

    @classmethod
    def from_environment(cls) -> "Settings":
        home = Path.home() / ".odoo-test-v2"
        return cls(
            database=Path(os.environ.get("OQA_STUDIO_DB", home / "studio.db")).expanduser(),
            artifact_root=Path(os.environ.get("OQA_STUDIO_ARTIFACTS", home / "studio-artifacts")).expanduser(),
        )
