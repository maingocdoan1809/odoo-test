"""Capture a file delivered by a click in the current browser page."""
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp

from .errors import ToolError


@dataclass(frozen=True)
class DownloadedFile:
    filename: str
    path: Path
    size: int


def capture_download(o, target, caption):
    from playwright.sync_api import Error as BrowserError

    o.shot(caption, [target])
    try:
        with o.page.expect_download(timeout=10000) as event:
            o._click_target(target)
        download = event.value
        filename = download.suggested_filename
        safe_name = re.sub(r'[^\w. -]', "_", filename).strip(". ")[:180]
        directory = o.evidence_dir.parent / "downloads"
        directory.mkdir(exist_ok=True)
        path = Path(mkdtemp(dir=directory)) / f"file-{safe_name or 'download'}"
        download.save_as(path)
        return DownloadedFile(filename, path, path.stat().st_size)
    except (BrowserError, OSError) as exc:
        raise ToolError(f"Could not capture a browser download after {caption!r}: {exc}", o.diagnose()) from exc
