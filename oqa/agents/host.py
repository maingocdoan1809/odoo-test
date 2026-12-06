"""Call Claude Code, Codex or Copilot CLI with prompts and return their final text."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from functools import lru_cache
from pathlib import Path

from .. import OqaError, paths

HOSTS = ("claude", "codex", "copilot")
REFUSAL = re.compile(r"\b(?:rate limit|weekly limit|usage limit|quota|credit balance|out of credits|unauthorized|not logged in|login required|overloaded)\b", re.I)
# role -> model per host. Writing and fixing scripts needs a capable model; analysis too.
MODELS = {
    "claude": {"analyze": "sonnet", "write": "sonnet", "fix": "sonnet", "digest": "haiku"},
    "codex": {"analyze": None, "write": "gpt-6.2-sol", "fix": "gpt-6.2-sol", "digest": None},   # None: the CLI's default model
    "copilot": {"analyze": None, "write": None, "fix": None, "digest": None},
}


class HostError(OqaError):
    pass


def settings():
    return paths.read_json(paths.home() / "settings.json", {}) or {}


def available():
    return [h for h in HOSTS if shutil.which(h)]


@lru_cache(maxsize=1)
def _parent_host():
    """Find the nearest agent CLI above this process, including through shell shims."""
    if os.name == "nt":
        cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
               "Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name | "
               "ForEach-Object { '{0} {1} {2}' -f $_.ProcessId,$_.ParentProcessId,$_.Name }"]
    else:
        cmd = ["ps", "-ax", "-o", "pid=,ppid=,comm="]
    try:
        rows = subprocess.check_output(cmd, encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    parents = {}
    for row in rows.splitlines():
        fields = row.split(maxsplit=2)
        if len(fields) == 3 and fields[0].isdigit() and fields[1].isdigit():
            parents[int(fields[0])] = int(fields[1]), Path(fields[2]).stem.lower()
    pid = os.getppid()
    while pid in parents:
        parent, executable = parents.pop(pid)
        if executable in HOSTS:
            return executable
        if executable == "copilot-shim":
            return "copilot"
        pid = parent
    return None


def _active_host():
    parent = _parent_host()
    if parent:
        return parent
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if os.environ.get("CLAUDECODE"):
        return "claude"
    return None


def pick_host():
    want = _active_host() or os.environ.get("OQA_HOST") or settings().get("host")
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
    return custom.get(role, MODELS[host].get("fix" if role == "verify" else role))


def command(host, model, prompt_file, out_file, *, image=None):
    """The argv for one non-interactive call with no tools. The prompt is read from a file (long prompts, any characters)."""
    if host == "claude":
        cmd = ["claude", "-p", "--output-format", "text", "--disallowedTools", "Bash,Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch,Agent,Task"]
        if model:
            cmd += ["--model", model]
        return cmd, "stdin"
    if host == "codex":
        cmd = ["codex", "exec", "-s", "read-only", "--skip-git-repo-check", "-o", str(out_file)]
        if image:
            cmd += ["--image", str(image)]
        cmd += ["--disable", "shell_tool", "--disable", "skill_search", "-c", 'web_search="disabled"']
        if model:
            cmd += ["-m", model]
        return cmd + ["-"], "stdin"
    if host == "copilot":
        cmd = ["copilot", "-s", "--deny-tool", "shell", "--deny-tool", "write"]
        if image:
            cmd += ["--attachment", str(image)]
        if model:
            cmd += ["--model", model]
        return cmd + ["-p", "@PROMPT@"], "arg"
    raise HostError(host)


def run_cli(host, cmd, stdin, cwd, timeout, *, out_file=None):
    """Run one CLI turn: (completed process, answer text). The answer of codex is its last-message file."""
    try:
        proc = subprocess.run(cmd, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, cwd=cwd, env={**os.environ, "PYTHONUTF8": "1"})
    except subprocess.TimeoutExpired as error:
        raise HostError(f"{host} did not answer within {timeout}s") from error
    text = paths.clean(out_file.read_text(encoding="utf-8") if out_file and Path(out_file).is_file() else proc.stdout).strip()
    return proc, text


def failure(host, proc, text, prompt):
    """None when the turn answered; otherwise (is_refusal, message)."""
    if proc.returncode == 0 and text:
        return None
    stderr = paths.clean(proc.stderr).replace(prompt, "", 1).strip()
    lines = [line.strip() for output in (text, stderr) for line in output.splitlines()
             if line.strip() and not line.lstrip().lower().startswith("warning:")]
    refusal = next((line for line in reversed(lines) if REFUSAL.search(line) and (host != "codex" or line.lower().startswith("error:"))), None)
    if refusal:
        return True, f"{host} refused the request: {refusal[:600]}"
    return False, "\n".join(lines)[-600:] or f"exit {proc.returncode}, empty answer"


def ask(role, prompt, *, host=None, timeout=600, log_dir=None, image=None):
    """Send `prompt`, return the agent's final text. Retries once on a transient failure; an API refusal stops (raises)."""
    host = host or pick_host()
    model = model_for(host, role)
    with tempfile.TemporaryDirectory(prefix="oqa-ask-") as tmp:
        pf, of = Path(tmp) / "prompt.md", Path(tmp) / "out.txt"
        pf.write_text(prompt, encoding="utf-8")
        cmd, mode = command(host, model, pf, of, image=image) if image else command(host, model, pf, of)
        cmd[0] = shutil.which(cmd[0]) or cmd[0]      # Windows: npm CLIs are .cmd files that CreateProcess cannot find by bare name
        if mode == "arg":
            cmd = [prompt if c == "@PROMPT@" else c for c in cmd]
        last = ""
        for attempt in (1, 2):
            started = time.time()
            try:
                proc, text = run_cli(host, cmd, prompt if mode == "stdin" else None, tmp, timeout,
                                     out_file=of if host == "codex" else None)
            except HostError as error:
                last = str(error)
                continue
            if log_dir:
                paths.write_text(Path(log_dir) / f"{role}-{int(started)}-{Path(tmp).name}-{attempt}.log",
                                 f"$ {' '.join(cmd[:8])}\n--- prompt ---\n{prompt}\n--- out ---\n{text}\n--- err ---\n{paths.clean(proc.stderr)}")
            problem = failure(host, proc, text, prompt)
            if problem is None:
                return text
            if problem[0]:
                raise HostError(problem[1])
            last = problem[1]
        raise HostError(f"{host} failed: {last}")


# A conversation per case run: the brief is sent once and later turns resume the CLI's own session, so they carry only
# what is new (each CLI caches the earlier turns). claude: --session-id U, then --resume U (sessions are kept per working
# directory). codex: `exec --json` reports thread.started, then `exec resume ID`. copilot: --session-id U creates or resumes.
def session_command(host, model, session, *, resume, out_file, image=None):
    if host == "claude":
        cmd = ["claude", "-p", "--output-format", "text", "--disallowedTools", "Bash,Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch,Agent,Task",
               *(["--resume", session] if resume else ["--session-id", session])]
        return cmd + (["--model", model] if model else []), "stdin"
    if host == "codex":
        head = ["codex", "exec", "resume", session, "-c", 'sandbox_mode="read-only"'] if resume else ["codex", "exec", "-s", "read-only"]
        cmd = head + ["--json", "--skip-git-repo-check", "-o", str(out_file), "--disable", "shell_tool", "--disable", "skill_search",
                      "-c", 'web_search="disabled"'] + (["--image", str(image)] if image else [])
        return cmd + (["-m", model] if model else []) + ["-"], "stdin"
    if host == "copilot":
        cmd = ["copilot", "-s", f"--session-id={session}", "--deny-tool", "shell", "--deny-tool", "write"]
        cmd += (["--attachment", str(image)] if image else []) + (["--model", model] if model else [])
        return cmd + ["-p", "@PROMPT@"], "arg"
    raise HostError(host)


def codex_thread(stdout):
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "thread.started" and event.get("thread_id"):
            return event["thread_id"]
    return None


class Conversation:
    """send(role, text) -> answer. The first text is the brief; a resumed turn only adds to it.
    When a resume fails (session lost), a new session starts with the brief and the turn together."""

    stateful = True

    def __init__(self, work_dir, *, host=None, log_dir=None, timeout=600):
        self.host = host or pick_host()
        self.model = model_for(self.host, "fix")
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir, self.timeout = log_dir, timeout
        self.session, self.started, self.brief, self.turns = self._new_id(), False, "", 0

    def _new_id(self):
        return None if self.host == "codex" else str(uuid.uuid4())

    def send(self, role, text, *, image=None):
        if not self.started:
            self.brief = text
            return self._turn(role, text, image, resume=False)
        try:
            return self._turn(role, text, image, resume=True)
        except HostError as error:
            if "refused the request" in str(error):
                raise
            self.started, self.session = False, self._new_id()
            return self._turn(role, self.brief + "\n\n" + text, image, resume=False)

    def _turn(self, role, text, image, *, resume):
        out = self.work_dir / f"answer-{self.turns + 1:02d}.txt"
        cmd, mode = session_command(self.host, self.model, self.session, resume=resume, out_file=out, image=image)
        cmd[0] = shutil.which(cmd[0]) or cmd[0]
        if mode == "arg":
            cmd = [text if c == "@PROMPT@" else c for c in cmd]
        proc, answer = run_cli(self.host, cmd, text if mode == "stdin" else None, self.work_dir, self.timeout,
                               out_file=out if self.host == "codex" else None)
        self.turns += 1
        if self.host == "codex" and not resume:
            self.session = codex_thread(proc.stdout)
        if self.log_dir:
            paths.write_text(Path(self.log_dir) / f"{role}-{self.turns:02d}-{'resume' if resume else 'new'}.log",
                             f"$ {' '.join(cmd[:8])}\nsession: {self.session}\n--- sent ---\n{text}\n--- answer ---\n{answer}\n"
                             f"--- err ---\n{paths.clean(proc.stderr)[-2000:]}")
        problem = failure(self.host, proc, answer, text)
        if problem:
            raise HostError(problem[1] if problem[0] else f"{self.host} failed: {problem[1]}")
        if not self.session:
            raise HostError(f"{self.host} did not report a session id; the conversation cannot be resumed")
        self.started = True
        return answer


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
