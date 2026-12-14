"""Authoring prompts: step-by-step walkthroughs of common Cust tasks.

Each prompt is a Markdown template in this folder with `$name` placeholders (string.Template,
so Marble and XML braces need no escaping; write a literal `$` as `$$`). `_rules.md` is
appended to every prompt as `$rules`.
"""

from __future__ import annotations

from pathlib import Path
from string import Template

HERE = Path(__file__).parent


def names() -> list[str]:
    return sorted(p.stem for p in HERE.glob("*.md") if not p.stem.startswith("_"))


def render(prompt: str, /, **values: str) -> str:
    text = (HERE / f"{prompt}.md").read_text("utf-8")
    rules = (HERE / "_rules.md").read_text("utf-8")
    return Template(text).safe_substitute(rules=rules, **{k: (v or "").strip() for k, v in values.items()})
