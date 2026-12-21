"""The skills are what an agent follows: they must name only commands, flags and operations that exist."""
import re
from pathlib import Path

import pytest

from oqa.cli import build_parser
from oqa.recipe import ops

SKILLS = Path(__file__).resolve().parents[1] / "skills"
EXPECTED = {"init", "create-workspace", "bd", "analyze", "start", "run", "dashboard"}
COMMAND = re.compile(r"`oqa ((?:--json )?[a-z][a-z-]*(?: [a-z][a-z-]*)?)")


def commands():
    """{('workspace', 'create'), ('run',), ...} from the real parser."""
    found = set()
    parser = build_parser()
    for name, sub in parser._subparsers._group_actions[0].choices.items():
        inner = [a for a in sub._actions if a.__class__.__name__ == "_SubParsersAction"]
        found |= {(name, action) for action in inner[0].choices} if inner else set()
        if not inner or not inner[0].required:                              # `oqa dashboard` alone is a command too
            found.add((name,))
    return found


def test_there_is_one_skill_per_step_of_the_flow_with_a_name_and_a_description():
    assert {p.parent.name for p in SKILLS.glob("*/SKILL.md")} == EXPECTED
    for name in EXPECTED:
        text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
        head = text.split("---")[1]
        assert f"name: {name}\n" in head and re.search(r"^description: .{40,}", head, re.M)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_oqa_command_a_skill_mentions_exists(name):
    real = commands()
    for path in (SKILLS / name).glob("*.md"):
        for match in COMMAND.findall(path.read_text(encoding="utf-8")):
            words = match.replace("--json ", "").split()
            assert (words[0],) in real or tuple(words[:2]) in real, f"{path.name}: `oqa {match}` is not a command"


def real_flags():
    """Every long option of every command and subcommand of the real parser."""
    flags, stack = {"--help", "--json", "--version"}, [build_parser()]
    while stack:
        parser = stack.pop()
        for action in parser._actions:
            flags |= {o for o in action.option_strings if o.startswith("--")}
            if hasattr(action, "choices") and isinstance(action.choices, dict):
                stack += list(action.choices.values())
    return flags


def test_every_flag_the_skills_write_exists_on_a_real_command():
    written = set()
    for path in SKILLS.glob("*/*.md"):
        text = re.sub(r"```json.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)          # JSON examples are not command lines
        written |= set(re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", text))
    assert written - real_flags() == set(), "flags in the skills that no command has"
    assert {"--headless", "--no-live", "--resume", "--rerun", "--stop", "--offline", "--analysis", "--mode"} <= written


def test_the_recipe_reference_lists_exactly_the_operations_a_recipe_may_use():
    text = (SKILLS / "start" / "recipe-reference.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"^\| `([a-z.\-_]+)` \|", text, re.M))
    assert listed == set(ops.OPS)


def test_the_analysis_reference_has_every_key_the_schema_requires():
    text = (SKILLS / "analyze" / "analysis-format.md").read_text(encoding="utf-8")
    for key in ("format", "id", "workspace", "source", "sha256", "cases", "verdict", "steps", "action_source", "expected_source", "questions", "skip_reason"):
        assert f'"{key}"' in text or key in text
