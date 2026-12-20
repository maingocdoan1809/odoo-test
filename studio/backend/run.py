import argparse
import os
import threading
import time
import webbrowser

import uvicorn


def _open_later(url: str) -> None:
    time.sleep(1.0)
    webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(description="Run OQA Studio on localhost")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--open", action="store_true", help="Open OQA Studio in the default browser")
    options = parser.parse_args()
    if options.open and not os.environ.get("OQA_NO_BROWSER"):
        threading.Thread(target=_open_later, args=(f"http://127.0.0.1:{options.port}/",), daemon=True).start()
    uvicorn.run("oqa_studio.app:app", host="127.0.0.1", port=options.port, proxy_headers=False)


if __name__ == "__main__":
    main()
