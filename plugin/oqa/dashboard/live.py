"""The live command view: every command a session or an exploration browser runs, with its input and output, as it happens."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs  # noqa: F401  (query dicts come from server.py already parsed)

from .. import home
from ..errors import OqaError
from .server import Page, open_url, serve

PAGE = """<!doctype html><meta charset="utf-8"><title>oqa live</title>
<style>
body{font:14px system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1d2530}
header{padding:10px 16px;background:#1d2530;color:#fff;display:flex;gap:16px;align-items:baseline}
header b{font-size:16px}#state{opacity:.8}
main{display:grid;grid-template-columns:300px 1fr;gap:12px;padding:12px}
section{background:#fff;border:1px solid #dde1e6;border-radius:6px;padding:10px;overflow:auto;max-height:calc(100vh - 90px)}
h2{font-size:13px;margin:0 0 8px;text-transform:uppercase;letter-spacing:.04em;color:#5b6573}
.case{padding:6px 8px;border-radius:4px;margin-bottom:4px;border-left:4px solid #bbb;background:#fafbfc}
.PASS{border-color:#2e9e5b}.FAIL{border-color:#d64545}.BLOCKED{border-color:#d99a1c}.PAUSED{border-color:#8a5cd6}.RUNNING{border-color:#2f6fdb}
.step{font-size:12px;margin-left:10px;color:#44505f}
.cmd{border:1px solid #e3e6ea;border-radius:5px;margin-bottom:8px}
.cmd>div{padding:5px 8px}.head{background:#eef1f5;display:flex;gap:10px;font-weight:600}
.head .ok{color:#2e9e5b}.head .bad{color:#d64545}.head .wait{color:#2f6fdb}
pre{margin:0;white-space:pre-wrap;word-break:break-word;font:12px ui-monospace,monospace}
.label{color:#5b6573;font-size:11px;text-transform:uppercase}
img{max-width:320px;border:1px solid #dde1e6;margin:4px 6px 0 0;cursor:zoom-in}
</style>
<header><b>oqa live</b><span id="where"></span><span id="state"></span></header>
<main><section><h2>Cases</h2><div id="cases"></div></section><section><h2>Commands (input and output)</h2><div id="log"></div></section></main>
<script>
const token = new URLSearchParams(location.search).get('token');
let after = 0, rows = {};
const esc = s => String(s ?? '').replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const json = v => v === null || v === undefined ? '' : esc(typeof v === 'string' ? v : JSON.stringify(v, null, 1));
async function tick() {
  try {
    const d = await (await fetch('data?token=' + token + '&after=' + after)).json();
    document.getElementById('where').textContent = d.title;
    document.getElementById('state').textContent = d.state;
    document.getElementById('cases').innerHTML = d.cases.map(c => '<div class="case ' + c.status + '"><b>' + esc(c.id) + '</b> ' + esc(c.status) +
      (c.reason ? '<div class="step">' + esc(c.reason) + '</div>' : '') +
      c.steps.map(s => '<div class="step">' + esc(s.n) + '. ' + esc(s.status) + ' ' + esc(s.action) + (s.actual ? ' → ' + esc(s.actual) : '') + '</div>').join('') + '</div>').join('');
    for (const e of d.events) { after = Math.max(after, e.seq); rows[e.key] = Object.assign(rows[e.key] || {}, e.event === 'command' ? {in: e} : {out: e}); }
    const log = document.getElementById('log'), atEnd = log.parentElement.scrollTop + log.parentElement.clientHeight >= log.parentElement.scrollHeight - 40;
    log.innerHTML = Object.keys(rows).map(k => { const r = rows[k], i = r.in || {}, o = r.out;
      const cls = !o ? 'wait' : (o.ok ? 'ok' : 'bad');
      return '<div class="cmd"><div class="head"><span class="' + cls + '">' + (!o ? 'running' : (o.ok ? 'ok' : 'failed')) + '</span><span>' + esc(i.case || '') + ' ' + esc(i.command || '') + '</span><span>' + esc(i.op || '') + '</span><span>' + esc(i.at || '') + '</span>' + (o && o.ms !== undefined ? '<span>' + (o.ms >= 1000 ? (o.ms / 1000).toFixed(1) + ' s' : o.ms + ' ms') + '</span>' : '') + '</div>' +
        '<div><div class="label">input</div><pre>' + json(i.input) + '</pre></div>' +
        (o ? '<div><div class="label">output</div><pre>' + json(o.message || '') + (o.data !== null && o.data !== undefined ? '\\n' + json(o.data) : '') + (o.actual !== null && o.actual !== undefined ? '\\nactual: ' + json(o.actual) : '') + '</pre>' +
        (o.evidence || []).map(p => '<a target="_blank" href="file?token=' + token + '&path=' + encodeURIComponent(p) + '"><img src="file?token=' + token + '&path=' + encodeURIComponent(p) + '"></a>').join('') + '</div>' : '') + '</div>'; }).join('');
    if (atEnd) log.parentElement.scrollTop = log.parentElement.scrollHeight;
  } catch (e) { document.getElementById('state').textContent = 'offline'; }
}
setInterval(tick, 800); tick();
</script>"""


def commands_file(folder: Path) -> Path:
    return next((p for p in (folder / "browser" / "commands.jsonl", folder / "commands.jsonl") if p.is_file()), folder / "commands.jsonl")


class LivePage(Page):
    """Reads the files a run writes; it never controls the run."""

    def __init__(self, token, folder: Path):
        self.token, self.folder, self.url = token, folder, ""

    def events(self, after):
        rows, pending = [], {}
        for event in (e for e in Journal_read(commands_file(self.folder)) if e["seq"] > after):
            key = f"{event.get('case', '')}|{event.get('command', '')}|{event['seq'] if event['event'] == 'command' else ''}"
            if event["event"] == "command":
                pending[(event.get("case"), event.get("command"))] = key
            else:
                key = pending.pop((event.get("case"), event.get("command")), f"o{event['seq']}")
            rows.append({**event, "key": key})
        return rows

    def cases(self):
        results = {p.stem: home.read_json(p) for p in sorted((self.folder / "results").glob("*.json"))}
        for p in sorted((self.folder / "run-state").glob("*.json")):
            state = home.read_json(p) or {}
            if p.stem not in results or state.get("status") in ("RUNNING", "PAUSED"):
                results[p.stem] = {"id": p.stem, "status": state.get("status", "RUNNING"), "reason": state.get("reason", ""),
                                   "steps": [state["steps"][k] for k in sorted(state.get("steps", {}), key=int)]}
        return [{k: r.get(k) for k in ("id", "status", "reason", "steps")} for r in results.values() if r]

    def get(self, path, query):
        if path == "/data":
            after = int((query.get("after") or ["0"])[0])
            meta = home.read_json(self.folder / "session.json") or home.read_json(self.folder / "daemon.json") or {}
            data = {"title": f"{meta.get('workspace') or meta.get('ws', '')} {meta.get('id', '')}".strip() or self.folder.name,
                    "state": time.strftime("%H:%M:%S"), "cases": self.cases(), "events": self.events(after)}
            return 200, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json"
        if path == "/file":
            target = (self.folder / (query.get("path") or [""])[0]).resolve()
            roots = (self.folder.resolve(), self.folder.resolve() / "browser")
            if not any(target.is_relative_to(root) for root in roots) or not target.is_file() or target.suffix.lower() not in (".png", ".jpg"):
                return 404, "Not found"
            return 200, target.read_bytes(), "image/png"
        return 200, PAGE


def Journal_read(path):
    from ..home import Journal
    return Journal(path).events() if Path(path).is_file() else []


def main(argv=None):
    folder = Path((argv or sys.argv)[sys.argv.index("--dir") + 1 if argv is None else argv.index("--dir") + 1])
    page = serve(lambda token: LivePage(token, folder), open_browser=False,
                 announce=lambda url: home.write_json(folder / "live.json", {"url": url, "pid": os.getpid()}), idle_seconds=30 * 60)
    return page


def start_live(folder: Path, open_browser=True) -> str:
    """Start the viewer for `folder` in the background (it outlives `oqa run`), open it in the browser, return its URL."""
    plugin = Path(__file__).resolve().parents[2]
    (folder / "live.json").unlink(missing_ok=True)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS if os.name == "nt" else 0
    python = home.venv_python() if home.venv_python().is_file() else Path(sys.executable)
    subprocess.Popen([str(python), "-m", "oqa.dashboard.live", "--dir", str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags, start_new_session=os.name != "nt",
                     env={**os.environ, "PYTHONPATH": os.pathsep.join([str(plugin), os.environ.get("PYTHONPATH", "")]), "PYTHONUTF8": "1"})
    for _ in range(100):
        info = home.read_json(folder / "live.json")
        if info:
            if open_browser:
                open_url(info["url"])
            return info["url"]
        time.sleep(0.1)
    raise OqaError("The live view did not start.")


if __name__ == "__main__":
    main()
