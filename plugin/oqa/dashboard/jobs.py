"""Commands the dashboard runs itself as `oqa ...` subprocesses (run, stop, approve, check, report): the CLI stays the one way to do things."""
import subprocess
import threading
import time

from .. import home
from ..browser import process

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def run(argv, label, session=None, on_exit=None) -> dict:
    """Start `oqa <argv>` in the background. Returns the job record (it keeps filling as the process runs)."""
    job = {"id": home.new_id("j-"), "label": label, "argv": argv, "session": session, "status": "running",
           "started": time.time(), "ended": None, "exit": None, "output": []}
    child = subprocess.Popen([process.python(), "-m", "oqa", *argv], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", env=process.module_env(), stdin=subprocess.DEVNULL)
    with _lock:
        _jobs[job["id"]] = job

    def pump():
        for line in child.stdout:
            job["output"] = (job["output"] + [line.rstrip()])[-200:]
        job["exit"] = child.wait()
        job.update(status="done" if job["exit"] == 0 else "failed", ended=time.time())
        if on_exit:
            on_exit(job)

    threading.Thread(target=pump, daemon=True).start()
    return job


def get(job_id) -> dict | None:
    return _jobs.get(job_id)


def running_for(session) -> dict | None:
    with _lock:
        return next((j for j in _jobs.values() if j["session"] == session and j["status"] == "running" and j["argv"][:1] == ["run"]), None)


def wait(job, seconds=60):
    end = time.time() + seconds
    while job["status"] == "running" and time.time() < end:
        time.sleep(0.1)
    return job
