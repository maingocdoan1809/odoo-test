"""Start Chromium with the supported installed-browser fallbacks."""
from .. import OqaError


HEADLESS_ARGS = [
    "--disable-gpu",
    "--disable-extensions",
    "--mute-audio",
    "--no-first-run",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--metrics-recording-only",
]


def launch(pw, headless=True, *, with_channel=False):
    """Chromium from Playwright; without it (proxy, offline) the Edge or Chrome already installed."""
    errors = []
    args = list(HEADLESS_ARGS) if headless else ["--start-maximized"]
    for channel in (None, "msedge", "chrome"):
        options = {"headless": headless, "args": args, **({"channel": channel} if channel else {})}
        try:
            browser = pw.chromium.launch(**options)
            return (browser, channel or "chromium") if with_channel else browser
        except Exception as e:
            errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0]}")
    raise OqaError("No browser could start: " + " | ".join(errors) + ". Run: oqa doctor --fix")
