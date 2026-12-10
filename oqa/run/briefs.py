"""Files and first message for the case agents of a coordinating session.

`common/` (once per session) holds the rules and the whole oqa.ui API; each case gets a `brief.md`. The agent receives the same
text in its first message (`bundle`), so it needs no file reads: every extra command re-reads the whole conversation.
"""
from .. import paths
from . import prompts
from .context import build_context, case_dir, session_dir


def common_dir(sid):
    return session_dir(sid) / "common"


def _common_text():
    return "\n".join([
        "# Common to every case of this session", "",
        "Write the Python test script for ONE approved Odoo testcase. The script implements every approved step in order, with",
        "`with o.step(n, \"...\")` and the same numbers, and keeps the approved expectations. Never substitute a different field",
        "with a similar name; if a checked field is not on the form, verify it via developer mode (`o.expect_record_data`).", "",
        prompts.rules()])


def write_common(sid):
    """Written once per session; returns the folder."""
    folder = common_dir(sid)
    paths.write_text(folder / "common.md", _common_text())
    paths.write_text(folder / "api.md", prompts.api())
    return folder


def write_brief(sid, cid, rpc=None, context=None):
    """The case's own brief (steps, rules of this case, screens, knowledge): returns its path."""
    from .. import store
    context = context or build_context(sid, store.case(sid, cid), rpc)
    path = case_dir(sid, cid) / "brief.md"
    paths.write_text(path, f"Rules: {common_dir(sid) / 'common.md'}\nAPI: {common_dir(sid) / 'api.md'}\n\n{context}")
    return path


def bundle(context):
    """The first message body: rules, the case, then the whole API (the case comes before the long reference)."""
    return "\n\n".join([_common_text(), "# Your case\n\n" + context, prompts.api()])
