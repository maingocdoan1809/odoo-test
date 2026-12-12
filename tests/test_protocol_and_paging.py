import io
import json

from oqa import runner
from oqa.run import mailbox


def test_short_message_is_returned_unchanged():
    assert mailbox.page("hello\nworld", 1, "cmd") == "hello\nworld"


def test_long_message_is_paged_and_every_page_says_what_follows():
    text = "snapshot=" + "x" * (mailbox.PAGE_CHARS + 100) + "\n"
    text += "".join(f"line {i} " + "x" * 90 + "\n" for i in range(1000))
    first = mailbox.page(text, 1, "run next")
    assert len(first) < mailbox.PAGE_CHARS + 300 and "[part 1/" in first and "run next --part 2" in first
    pages, n = [], 1
    while True:
        out = mailbox.page(text, n, "run next")
        pages.append(out.rsplit("\n[part", 1)[0])
        if "Last part" in out:
            break
        n += 1
    assert "".join(pages) == text


def test_runner_skips_lines_that_are_not_json():
    class Proc:
        stdout = io.StringIO('Debugger attached\n\n[1, 2]\n' + json.dumps({"progress": {"status": "RUNNING", "n": 1}}) + "\n" + json.dumps({"ok": 1}) + "\n")
    live = runner.LiveProc.__new__(runner.LiveProc)
    live.proc, live.session, live.case, live.execution = Proc, "s", "c", None
    live._activity = lambda *a, **k: None
    assert live._line() == {"ok": 1}
