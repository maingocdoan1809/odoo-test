"""The agent of a case is a sub-agent of the coordinating Claude session, reached through files instead of a CLI.

run_case calls `Mailbox(role, text)` where it used to call the agent: the message is written to turn-NN.md and the
call waits for answer-NN.txt. The sub-agent reads a turn with `oqa session next`, writes its reply with `oqa session reply`
(the same three answer forms as before: a script, a VERDICT line, a PROBE). Nothing is sent twice: the brief of the case
is a file, and each later turn carries only what is new.
"""
import json
import os
import time
from contextlib import suppress
from pathlib import Path

from .. import store
from ..agents import host
from .context import case_dir

WAIT_FOR_ANSWER = 1800            # hard cap before giving up on a silent sub-agent
STALL_AFTER = 60                  # seconds a turn may stay unread before the coordinator is woken with fresh knowledge


def launcher():
    """The command a sub-agent types to reach oqa: the launcher that started this process, else `python -m oqa`."""
    return os.environ.get("OQA_LAUNCHER") or "python -m oqa"


def folder(sid, cid):
    return case_dir(sid, cid) / "mail"


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.01 * (attempt + 1))


def _read(path, encoding="utf-8"):
    path = Path(path)
    for attempt in range(10):
        try:
            return path.read_text(encoding=encoding)
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.01 * (attempt + 1))


def clear_mailbox(sid, cid):
    """Remove stale turn/answer/done files before a requeue or hint starts a fresh run."""
    d = folder(sid, cid)
    for old in d.glob("*") if d.is_dir() else []:
        old.unlink()


class Mailbox:
    kept = True                   # run_case treats it like a kept conversation: first turn in full, then only news

    def __init__(self, sid, cid, *, run_id="", timeout=WAIT_FOR_ANSWER, stall_after=STALL_AFTER, poll=0.5, stop=None, deadline=None):
        self.sid, self.cid, self.run_id = sid, cid, run_id
        self.timeout, self.stall_after, self.poll = timeout, stall_after, poll
        self.stop = stop or (lambda: False)
        self.deadline = deadline
        self.dir, self.n = folder(sid, cid), 0
        clear_mailbox(sid, cid)
        self.dir.mkdir(parents=True, exist_ok=True)

    stateful = True

    def answer_file(self, n):
        """One new file per turn: the Write tool refuses to overwrite a file it has not read, which made agents resend the old script."""
        return self.dir / f"reply-{n:02d}.txt"

    def first_turn(self, bundle):
        raw_oqa, reply = launcher(), self.dir / "reply-NN.txt"
        oqa = f'"{raw_oqa}"' if " " in raw_oqa and not raw_oqa.startswith(('"', "'", "python ")) else raw_oqa
        if self.deadline is not None:
            return (f"Case {self.cid}. Write your answer to the file in this turn's header, then run "
                    f'`{oqa} session reply --session {self.sid} --case {self.cid} "<that file>"`. '
                    "Continue until DONE. Only run oqa commands and write the reply file.\n\n" + bundle)
        return "\n".join([
            f"Session {self.sid}, case {self.cid}. This message holds everything you need: how to answer, the rules, the API and your case.",
            "", "How to answer every message (this one and the later ones):",
            f"- write your answer to the file named in the header of each message ({reply}, NN = the turn number: every turn has its own new file), then run "
            f'`{oqa} session reply --session {self.sid} --case {self.cid} "<that file>"`;',
            "- that command prints the next message: answer it the same way, until a message says DONE. Run "
            f"`{oqa} session next --session {self.sid} --case {self.cid}` only after a line starting with WAIT;",
            "- run only oqa commands (and `oqa sitemap`, `oqa knowledge add` when you need them). Do not read or search other files, "
            "do not run git: every extra command costs the whole conversation again;",
            f"- to ask the user a decision, run `{oqa} session ask --session {self.sid} --case {self.cid} \"question\"` (Bash timeout 600000 ms): it shows the question "
            "on the user's dashboard and waits for the answer; it prints `ANSWER from the user: ...`. On `NO ANSWER YET` run "
            f"`{oqa} session answer --session {self.sid} --case {self.cid}` until the answer comes. Never end your turn to ask.", "",
            "Write a complete script for the approved case below. Use its screen XML IDs and check every approved step.",
            "Before a script has run, PROBE screen or sitemap can retrieve metadata. Browser inspection needs a live browser.",
            "Use technical names with expect_visible(button=...) and expect_absent(button=...). Use expect_control_state for labels.",
            "", bundle])

    def __call__(self, role, text, *, image=None, **_):
        self.n += 1
        head = (f"[turn {self.n}, role {role}]\nAnswer file for THIS turn (a new file: write it directly, no read first): {self.answer_file(self.n)}"
                + (f"\nEvidence image (read it): {image}" if image else ""))
        turn_path = self.dir / f"turn-{self.n:02d}.md"
        body = head + "\n\n" + text
        _write(turn_path, body)
        case = store.case(self.sid, self.cid)
        kind = "agent_waiting" if self.n == 1 else "agent_turn_ready"
        store.event(self.sid, kind, self.cid, {"launcher": launcher(), "attempt": case["attempts"],
                                               "turn": self.n, "role": role})
        answer = self.dir / f"answer-{self.n:02d}.txt"
        started, stalled = time.time(), False
        read_flag = self.dir / f"read-{self.n:02d}.flag"      # written by next_turn: the agent has the turn in hand
        while not answer.is_file():
            if self.stop():
                raise host.HostError("the run was stopped")
            if self.deadline is not None:
                if read_flag.is_file():
                    self.deadline.start()
                self.deadline.check()
            elapsed = time.time() - started
            if not stalled and self.stall_after is not None and elapsed >= self.stall_after and not read_flag.is_file():
                stalled = True
                extra, err = "", ""
                try:
                    from . import patterns
                    extra = patterns.case_knowledge_update(self.sid, self.cid)
                except Exception as e:
                    err = f"{type(e).__name__}: {e}"
                if extra:
                    _write(turn_path, body + "\n\n## Additional Knowledge & Patterns (auto-added after stall)\n" + extra)
                store.event(self.sid, "agent_stalled", self.cid, {
                    "turn": self.n, "role": role, "waited_s": round(elapsed, 1),
                    "knowledge_added": bool(extra), "knowledge_error": err, "turn_file": str(turn_path), "launcher": launcher(),
                })
            if elapsed > self.timeout:
                raise host.HostError(f"the sub-agent of {self.cid} did not answer in {self.timeout // 60} min")
            time.sleep(min(self.poll, self.deadline.remaining()) if self.deadline is not None else self.poll)
        if self.deadline is not None:
            self.deadline.start()
            self.deadline.check()
        return _read(answer, "utf-8-sig")

    def finish(self, result):
        payload = {"verdict": result.get("verdict"), "error": str(result.get("error") or "")[:500]}
        if self.run_id:
            payload["run_id"] = self.run_id
        _write(self.dir / "done.json", json.dumps(payload, ensure_ascii=False))


def format_review_feedback(reason, *, target_step=None, patch_mode="extend"):
    """Message sent to a waiting sub-agent when AI Reviewer rejects evidence/step while LiveProc stays open."""
    if patch_mode == "extend" and target_step is not None:
        return (f"AI Reviewer requested additional evidence/checks on step {target_step} (browser is STILL OPEN at the current state):\n"
                f"Reason: {reason}\n\n"
                f"Reply with `EXTEND {target_step}` followed by a ```python``` block containing ONLY the extra capture/check commands "
                f"(e.g. `o.expect_tooltip(...)`, `o.shot(...)`, `o.expect_field(...)`). Earlier steps will NOT be re-run.")
    if patch_mode == "rewind" and target_step is not None:
        return (f"AI Reviewer rejected step {target_step} (browser is STILL OPEN; tool will rewind to step {target_step}):\n"
                f"Reason: {reason}\n\n"
                f"Reply with `STEP {target_step}` followed by a ```python``` block `with o.step({target_step}, ...):`.")
    return f"AI Reviewer rejected the candidate result:\nReason: {reason}\n\nReturn a corrected script."


PAGE_CHARS = 16000             # leave room for the continuation marker in shell output


def page(text, part=1, command=""):
    """One page of a long message, always with a footer saying whether more follows, so nothing is ever cut unseen."""
    chunks, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > PAGE_CHARS:
            room = PAGE_CHARS - len(current)
            chunks.append(current + line[:room])
            current, line = "", line[room:]
        if current and len(current) + len(line) > PAGE_CHARS:
            chunks.append(current)
            current = ""
        current += line
    chunks.append(current)
    if len(chunks) == 1:
        return text
    part = min(max(int(part or 1), 1), len(chunks))
    more = (f" More follows: run `{command} --part {part + 1}` and read it before you act." if part < len(chunks)
            else " Last part: you have the whole message, answer it now.")
    return f"{chunks[part - 1]}\n[part {part}/{len(chunks)}]{more}"


def next_turn(sid, cid, wait=120, poll=0.5, run_id=None, recover=False):
    """Text of the oldest turn without an answer; 'DONE ...' when the case ended; None when `wait` seconds pass."""
    box = folder(sid, cid)
    end = time.time() + wait
    while True:
        turns = sorted(box.glob("turn-*.md")) if box.is_dir() else []
        for turn in turns:
            if not (box / turn.name.replace("turn-", "answer-").replace(".md", ".txt")).is_file():
                text = _read(turn)
                read_flag = box / turn.name.replace("turn-", "read-").replace(".md", ".flag")
                with suppress(FileExistsError):
                    read_flag.touch(exist_ok=False)
                first = box / "turn-01.md"
                if recover and turn != first and first.is_file():
                    brief = _read(first).partition("\n\n")[2]
                    return (text + "\n\n## Original case brief for recovery (reference only)\n"
                            "Reply to the current turn at the top. Do not answer the original request again.\n\n" + brief)
                return text
        done_file = box / "done.json"
        if done_file.is_file():
            raw = _read(done_file)
            if run_id:
                try:
                    if json.loads(raw).get("run_id") not in (None, run_id):
                        if time.time() >= end:
                            return None
                        time.sleep(poll)
                        continue
                except ValueError:
                    pass
            return "DONE " + raw
        if time.time() >= end:
            return None
        time.sleep(poll)


def reply(sid, cid, text):
    box = folder(sid, cid)
    for turn in sorted(box.glob("turn-*.md")) if box.is_dir() else []:
        answer = box / turn.name.replace("turn-", "answer-").replace(".md", ".txt")
        if not answer.is_file():
            _write(answer, text)
            return turn.stem
    raise host.HostError(f"{cid}: no message is waiting for an answer")


def reset(sid, cids):
    """Forget the messages of an earlier run, before any sub-agent of this run looks for them."""
    for cid in cids:
        box = folder(sid, cid)
        for old in box.glob("*") if box.is_dir() else []:
            old.unlink()
