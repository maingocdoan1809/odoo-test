"""Build the workbook and run the lab cases through `oqa script`, collecting one row per case.

    python run_cases.py build                      # writes ../oqa_logic_lab_cases.xlsx
    python run_cases.py run [ID ...] [--shadow 0]  # runs scripts, writes <out>/summary.json
Needs the oqa venv (openpyxl) and a running Odoo with oqa_logic_lab installed (workspace rtd)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from cases_def import CASES

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PY = os.path.expandvars(r"%USERPROFILE%\.odoo-test-v2\venv\Scripts\python.exe")


def build():
    """Write the workbook: ID, Title, Steps, Expected, Expected verdict."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Cases"
    ws.append(["ID", "Title", "Steps", "Expected", "Expected verdict"])
    for cid, _rule, title, steps, expected, verdict, _plan in CASES:
        ws.append([cid, title, steps, expected, verdict])
    out = HERE.parent / "oqa_logic_lab_cases.xlsx"
    wb.save(out)
    print("wrote", out)


def script_for(cid):
    """Find a scenario by its workbook ID, including the separate tool probes."""
    if cid.startswith("P"):
        return HERE / "probes" / f"{cid}.py"
    for group in ("view_rules", "order_workflows"):
        script = HERE / group / f"{cid}.py"
        if script.is_file():
            return script
    raise FileNotFoundError(f"No lab scenario with ID {cid!r}")


def run_one(cid, out, shadow):
    """Run one script; returns (verdict, seconds, result.json dict)."""
    plan = next((c[6] for c in CASES if c[0] == cid), {})                       # probes (P..) have no plan
    script = script_for(cid)
    plan_file = out / f"{cid}.plan.json"
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(REPO), OQA_SHADOW="1" if shadow else "0")
    folder = out / cid
    start = time.time()
    proc = subprocess.run([PY, "-m", "oqa", "script", str(script), "--ws", "rtd", "--case", cid,
                           "--plan", str(plan_file), "--out", str(folder)], capture_output=True, text=True, env=env, cwd=REPO)
    seconds = time.time() - start
    result = {}
    if (folder / "result.json").exists():
        result = json.loads((folder / "result.json").read_text(encoding="utf-8-sig"))
    return proc.returncode, seconds, result


def main(argv):
    """Entry: build or run."""
    if argv and argv[0] == "build":
        return build()
    shadow = "--shadow" not in argv or argv[argv.index("--shadow") + 1] != "0"
    ids = [a for a in argv[1:] if a[:1] in "LP" and a[1:].isdigit()] or [c[0] for c in CASES]
    out = Path(os.environ.get("LAB_OUT", HERE / "_runs" / time.strftime("%H%M%S")))
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for cid in ids:
        code, seconds, result = run_one(cid, out, shadow)
        rows.append({"id": cid, "verdict": result.get("verdict"), "source": result.get("verdict_source"),
                     "error_class": result.get("error_class"), "error": (result.get("error") or "")[:300],
                     "findings": [(f.get("code"), f.get("field")) for f in result.get("findings") or []],
                     "seconds": round(seconds, 1), "steps": [(s.get("n"), s.get("status")) for s in result.get("steps", [])]})
        print(cid, rows[-1]["verdict"], rows[-1]["source"], rows[-1]["error_class"], rows[-1]["seconds"], flush=True)
    (out / "summary.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print("summary:", out / "summary.json")


if __name__ == "__main__":
    main(sys.argv[1:])
