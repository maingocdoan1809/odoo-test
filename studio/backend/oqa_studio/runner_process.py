"""Keep OQA's process-local stop hook in the same process as its batch."""

import argparse
from pathlib import Path
from threading import Event, Thread

from oqa import cli, store
from oqa.run import batch


def monitor_stop(session_id: str, stop_file: Path, cursor: int, finished: Event) -> None:
    started = False
    while not finished.wait(0.1):
        if not stop_file.exists():
            continue
        if not started:
            events = store.events(session_id, after=cursor)
            started = any(event["kind"] == "phase" and event["data"].get("phase") == "RUN" for event in events)
            if events:
                cursor = events[-1]["rowid"]
        if started and not finished.is_set():
            batch.stop(session_id, reason="user")
            return


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--repair", action="store_true")
    config, args = parser.parse_known_args()
    finished = Event()
    stop_file = config.control.with_suffix(".stop")
    events = store.events(config.session)
    cursor = events[-1]["rowid"] if events else 0
    watcher = Thread(target=monitor_stop, args=(config.session, stop_file, cursor, finished), daemon=True)
    watcher.start()
    try:
        if config.repair:
            from oqa import analyze
            from oqa.run import repair

            repair_args = argparse.ArgumentParser()
            repair_args.add_argument("--scripts", required=True)
            repair_args.add_argument("--env", default="main")
            repair_args.add_argument("--parallel", type=int, default=1)
            repair_args.add_argument("--cases", required=True)
            repair_args.add_argument("--headed", action="store_true")
            settings = repair_args.parse_args(args)
            analyze.require_confirmed(config.session)
            edited = {item["case"] for item in repair.queue(config.session, settings.scripts) if item["edited"]}
            if edited != set(settings.cases.split(",")):
                raise ValueError("Edited repair set changed before runner started")
            repair.run(config.session, settings.scripts, env_name=settings.env,
                       headless=not settings.headed, parallel=settings.parallel, enforce_gates=True)
            batch.finish_if_ready(config.session)
            return 0
        return cli.main(["batch", "--session", config.session, *args])
    finally:
        finished.set()
        watcher.join()
        stop_file.unlink(missing_ok=True)
        config.control.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
