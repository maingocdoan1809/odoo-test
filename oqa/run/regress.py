"""Run the workspace's saved scripts on an environment, in parallel, without any agent. Exit code 1 when one is not PASS."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import paths, store
from .repair import FINAL


def scripts(ws):
    out = []
    for f in sorted((paths.ws_dir(ws) / "scripts").glob("*.py")):
        head = f.read_text(encoding="utf-8").splitlines()[:2]
        meta = {}
        if len(head) == 2 and head[0] == "# oqa script":
            try:
                meta = json.loads(head[1][2:])
            except ValueError:
                pass
        out.append({"name": f.name, "path": str(f), **meta})
    return out


def run(ws, env="main", jobs=4, only=None, headless=True):
    import subprocess
    import sys
    items = [s for s in scripts(ws) if not only or s.get("case") in only or s["name"] in only]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    root = paths.ws_dir(ws) / "regress" / f"{env}-{stamp}"

    def one(s):
        out = root / Path(s["name"]).stem
        out.mkdir(parents=True, exist_ok=True)
        plan = out / "plan.json"
        paths.write_json(plan, s.get("plan") or {})
        started = time.time()
        cmd = [sys.executable, "-m", "oqa.run.case", "--ws", ws, "--env", env, "--profile", s.get("profile", "admin"), "--script", s["path"],
               "--out", str(out), "--case", s.get("case", ""), "--plan", str(plan), "--run-id", time.strftime("%H%M%S") + "g"]
        if not headless:
            cmd.append("--headed")
        subprocess.run(cmd, cwd=str(Path(__file__).parent.parent.parent), capture_output=True, text=True, encoding="utf-8", errors="replace")
        res = paths.read_json(out / "result.json") or {"verdict": "ERROR", "error": "runner crashed"}
        secs = round(time.time() - started, 1)
        verdict = res["verdict"] if res["verdict"] in FINAL else "BLOCKED"
        store.record_regression(ws, env, s["name"], s.get("case", ""), verdict, {"error": res.get("error", ""), "out": str(out)}, secs)
        return {"script": s["name"], "case": s.get("case"), "verdict": verdict, "error": res.get("error", ""), "seconds": secs}

    started = time.time()
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        results = list(pool.map(one, items))
    secs = sorted(r["seconds"] for r in results) or [0]
    summary = {"env": env, "total": len(results), "pass": sum(r["verdict"] == "PASS" for r in results), "wall_s": round(time.time() - started, 1),
               "p50_s": secs[len(secs) // 2], "p95_s": secs[min(len(secs) - 1, int(len(secs) * 0.95))], "results": results, "folder": str(root)}
    paths.write_json(root / "summary.json", summary)
    return summary
