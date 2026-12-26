"""Authoring prompts: step-by-step walkthroughs of common Cust tasks.

Each prompt is a Markdown template in this folder with `$name` placeholders (string.Template,
so Marble and XML braces need no escaping; write a literal `$` as `$$`). `_rules.md` is
appended to every prompt as `$rules`.

Steps that depend on a design preference are written as blocks, each marker on its own line:
`<!-- if ui_structure=fragments -->`, optionally `<!-- else -->`, then `<!-- end -->`. The
`if` part is kept when the user chose that named option, the `else` part otherwise. The
preferences that go with the skills a prompt names are listed before its rules.
"""

from __future__ import annotations

import re
from pathlib import Path
from string import Template

from .. import preferences
from ..preferences import Preference

HERE = Path(__file__).parent

BLOCK = re.compile(
    r"^<!-- if (\w+)=(\w+) -->\r?\n(.*?)(?:^<!-- else -->\r?\n(.*?))?^<!-- end -->\r?\n", re.M | re.S
)
SKILL = re.compile(r"\bmarble-[a-z]+(?:-[a-z]+)*")


def names() -> list[str]:
    return sorted(p.stem for p in HERE.glob("*.md") if not p.stem.startswith("_"))


def blocks(prompt: str) -> list[tuple[str, str]]:
    """The (preference, option) pairs a prompt's blocks test."""
    return [(m[1], m[2]) for m in BLOCK.finditer((HERE / f"{prompt}.md").read_text("utf-8"))]


def render(prompt: str, prefs: list[Preference] | None = None, /, **values: str) -> str:
    prefs = prefs or []
    chosen = {(p.name, p.option) for p in prefs if p.option}
    text = (HERE / f"{prompt}.md").read_text("utf-8")
    text = BLOCK.sub(lambda m: m[3] if (m[1], m[2]) in chosen else (m[4] or ""), text)
    skills = set(SKILL.findall(text))
    relevant = [p for p in prefs if any(p.applies_to(s) for s in skills)]
    rules = preferences.prompt_section(relevant) + (HERE / "_rules.md").read_text("utf-8")
    return Template(text).safe_substitute(rules=rules, **{k: (v or "").strip() for k, v in values.items()})
