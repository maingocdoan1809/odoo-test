"""The only place that knows Claude Code, Codex and Copilot CLI. The core calls `ask(role, prompt)` and gets text back.
Agents get no tools: oqa gives them everything in the prompt and runs everything they write (PLAN.md §6).
Flags verified on 03/12/2026: claude 2.1.335, codex 0.172.0, copilot 1.0.119."""
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .. import OqaError, paths

HOSTS = ("claude", "codex", "copilot")
# role -> model per host. Writing and fixing scripts needs a capable model; analysis too.
MODELS = {
    "claude": {"analyze": "sonnet", "write": "sonnet", "fix": "sonnet", "digest": "haiku"},
    "codex": {"analyze": None, "write": None, "fix": None, "digest": None},          # None: the CLI's default model
    "copilot": {"analyze": None, "write": None, "fix": None, "digest": None},
}


class HostError(OqaError):
    pass


def settings():
    return paths.read_json(paths.home() / "settings.json", {}) or {}


def available():
    return [h for h in HOSTS if shutil.which(h)]


def pick_host():
    want = os.environ.get("OQA_HOST") or settings().get("host")
    have = available()
    if want:
        if want not in HOSTS:
            raise HostError(f"Unknown host {want!r}: choose one of {', '.join(HOSTS)}.")
        if want not in have:
            raise HostError(f"Host {want} is chosen but its CLI is not installed or not on PATH.")
        return want
    if not have:
        raise HostError("No AI CLI found (claude, codex or copilot). Install one and sign in, then run oqa doctor.")
    return have[0]


def model_for(host, role):
    custom = (settings().get("models") or {}).get(host, {})
    return custom.get(role, MODELS[host].get(role))


def command(host, model, prompt_file, out_file):
    """The argv for one non-interactive call with no tools. The prompt is read from a file (long prompts, any characters)."""
    if host == "claude":
        cmd = ["claude", "-p", "--output-format", "text", "--disallowedTools", "Bash,Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch,Agent,Task"]
        if model:
            cmd += ["--model", model]
        return cmd, "stdin"
    if host == "codex":
        cmd = ["codex", "exec", "-s", "read-only", "--skip-git-repo-check", "-o", str(out_file)]
        if model:
            cmd += ["-m", model]
        return cmd + ["-"], "stdin"
    if host == "copilot":
        cmd = ["copilot", "-s", "--deny-tool", "shell", "--deny-tool", "write"]
        if model:
            cmd += ["--model", model]
        return cmd + ["-p", "@PROMPT@"], "arg"
    raise HostError(host)


def ask(role, prompt, *, host=None, timeout=600, log_dir=None):
    """Send `prompt`, return the agent's final text. Retries once on a transient failure; an API refusal stops (raises)."""
    host = host or pick_host()
    model = model_for(host, role)
    with tempfile.TemporaryDirectory(prefix="oqa-ask-") as tmp:
        pf, of = Path(tmp) / "prompt.md", Path(tmp) / "out.txt"
        pf.write_text(prompt, encoding="utf-8")
        cmd, mode = command(host, model, pf, of)
        if mode == "arg":
            cmd = [prompt if c == "@PROMPT@" else c for c in cmd]
        last = ""
        for attempt in (1, 2):
            started = time.time()
            try:
                proc = subprocess.run(cmd, input=prompt if mode == "stdin" else None, capture_output=True, text=True,
                                      encoding="utf-8", errors="replace", timeout=timeout, cwd=tmp,
                                      env={**os.environ, "PYTHONUTF8": "1"})
            except subprocess.TimeoutExpired:
                last = f"{host} did not answer within {timeout}s"
                continue
            text = paths.clean(of.read_text(encoding="utf-8") if host == "codex" and of.is_file() else proc.stdout).strip()
            if log_dir:
                paths.write_text(Path(log_dir) / f"{role}-{int(started)}-{attempt}.log",
                                 f"$ {' '.join(cmd[:8])}\n--- prompt ---\n{prompt}\n--- out ---\n{text}\n--- err ---\n{paths.clean(proc.stderr)}")
            if proc.returncode == 0 and text:
                return text
            last = paths.clean(proc.stderr).strip()[-600:] or f"exit {proc.returncode}, empty answer"
            if any(w in last.lower() for w in ("rate limit", "quota", "credit", "unauthorized", "not logged", "login", "overloaded")):
                raise HostError(f"{host} refused the request: {last}")
        raise HostError(f"{host} failed: {last}")


def extract_json(text):
    """The first JSON object or array in an answer (agents sometimes wrap it in prose or ``` fences)."""
    for fence in ("```json", "```"):
        if fence in text:
            part = text.split(fence, 1)[1].split("```", 1)[0]
            try:
                return json.loads(part)
            except ValueError:
                pass
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise HostError("The agent's answer has no JSON.")
    start = min(starts)
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(text[start:], start):
        if in_str:
            esc = (ch == "\\") and not esc
            if ch == '"' and not esc:
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise HostError("The agent's JSON is cut off.")


def extract_code(text):
    """The Python script in an answer: the last ```python block, else the whole text if it defines test()."""
    if "```" in text:
        blocks = text.split("```")[1::2]
        py = [b.split("\n", 1)[1] if b.split("\n", 1)[0].strip() in ("python", "py") else b for b in blocks]
        py = [b for b in py if "def test(" in b]
        if py:
            return py[-1].strip() + "\n"
    if "def test(" in text:
        return text.strip() + "\n"
    raise HostError("The agent's answer has no script with def test(o, data).")
