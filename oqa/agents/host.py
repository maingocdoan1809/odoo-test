"""Reading what a case agent answers: its JSON and its script. oqa starts no AI CLI; the agents are sub-agents of the coordinating session."""
import errno
import json
import os
from contextlib import contextmanager

from .. import OqaError


class HostError(OqaError):
    pass


class RunnerBusy(OqaError):
    pass


@contextmanager
def run_lock(path):
    """Own a session across processes. The OS releases the lock on process exit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            if err.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK, errno.EWOULDBLOCK):
                raise
            raise RunnerBusy("This session already has an active runner.") from err
        yield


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
        lines = text.strip().splitlines()
        if lines[0].startswith("REPAIR:"):
            return "\n".join(lines[1:]).strip() + "\n"
        if lines[0].startswith("SCRIPT:"):
            lines[0] = lines[0].removeprefix("SCRIPT:").lstrip()
            return "\n".join(lines).strip() + "\n"
        return text.strip() + "\n"
    raise HostError("The agent's answer has no script with def test(o, data).")
