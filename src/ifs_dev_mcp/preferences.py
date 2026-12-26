"""The user's design preferences, from the `[preferences]` section of config.toml.

The skills describe what IFS supports; a preference only chooses between valid options. Each
preference goes with some skills: `read_skill` adds it to their SKILL.md, the server
instructions list it, the scaffolding tools for those file types mention it, and the prompts
that name those skills list it. A named option can also change a prompt's steps (see prompts).

A value is a named option of a known preference (`ui_structure = "fragments"`), a short rule in
the user's own words, or a table `{ rule = "...", skills = [...] }` that picks the skills. A
known name goes with its skills; any other name goes with every IFS skill (the `marble-*`
skills), not with other skills in the vault such as `obsidian-markdown`.
"""

from __future__ import annotations

from dataclasses import dataclass

# Known preferences: the skills they go with, and their named options.
KNOWN: dict[str, tuple[tuple[str, ...], dict[str, str]]] = {
    "ui_structure": (
        ("marble-client", "marble-projection", "marble-fragment"),
        {
            "fragments": "Prefer several fragments, included into fewer projections and clients, over one "
                         "projection and one client per feature area.",
            "projections": "Prefer one projection and one client per feature area over shared fragments.",
        },
    ),
    "value_lists": (
        ("marble-entity", "marble-enumeration"),
        {
            "lookups": "Prefer a lookup entity over an enumeration, even for values that won't change: its "
                       "values can be seen on a page and looked up through the API. Use an enumeration only "
                       "for a concrete reason.",
            "enumerations": "Prefer an enumeration for a fixed list of values; use a lookup entity when users "
                            "must be able to change the values.",
        },
    ),
    "cdb": (
        ("marble-views-storage",),
        {
            "per_feature": "One .cdb per feature: put the database changes of every entity in a feature in "
                           "one .cdb, not one per entity.",
            "per_entity": "One .cdb per entity change.",
        },
    ),
}

# The skill for each file type the scaffolding tools write.
KIND_SKILLS = {
    "entity": "marble-entity",
    "enumeration": "marble-enumeration",
    "lookup": "marble-entity",
    "utility": "marble-utility",
    "plsql": "marble-plsql",
    "plsvc": "marble-plsql",
    "views": "marble-views-storage",
    "storage": "marble-views-storage",
    "cdb": "marble-views-storage",
    "projection": "marble-projection",
    "client": "marble-client",
    "fragment": "marble-fragment",
}


# The IFS skills: a preference without its own skills goes with these.
IFS_SKILL_PREFIX = "marble-"


@dataclass(frozen=True)
class Preference:
    name: str
    rule: str
    skills: tuple[str, ...]  # empty: every IFS skill
    option: str | None = None  # the named option chosen (fragments), if the value was one

    def applies_to(self, skill: str) -> bool:
        return skill in self.skills if self.skills else skill.startswith(IFS_SKILL_PREFIX)


def parse(raw: dict) -> tuple[list[Preference], list[str]]:
    """The preferences in `raw` (the config's `[preferences]` table), and problems with it."""
    prefs: list[Preference] = []
    problems: list[str] = []
    if not isinstance(raw, dict):
        return [], ["preferences must be a table ([preferences])"]
    for name, value in raw.items():
        skills, options = KNOWN.get(name, ((), {}))
        if isinstance(value, dict):
            rule, skills = value.get("rule"), value.get("skills", skills)
            if isinstance(skills, str):
                skills = [skills]
            if not isinstance(rule, str) or not rule.strip() or not isinstance(skills, list | tuple):
                problems.append(f"preferences.{name} needs rule = \"...\" (and skills = [...], optional)")
                continue
        elif isinstance(value, str) and value.strip():
            rule = value
        else:
            problems.append(f"preferences.{name} must be a short rule (text) or a table with rule and skills")
            continue
        key = rule.strip().lower()  # option names match without regard to case
        option = key if key in options else None
        rule = options.get(key, rule.strip())
        prefs.append(Preference(name, rule, tuple(str(s) for s in skills), option))
    return prefs, problems


def for_skill(prefs: list[Preference], skill: str) -> list[Preference]:
    return [p for p in prefs if p.applies_to(skill)]


def for_kind(prefs: list[Preference], kind: str) -> list[Preference]:
    """The preferences that go with the skill for a scaffolded file type."""
    skill = KIND_SKILLS.get(kind)
    return for_skill(prefs, skill) if skill else []


def skill_section(prefs: list[Preference]) -> str:
    """The text `read_skill` adds to a SKILL.md."""
    if not prefs:
        return ""
    lines = [
        "",
        "## User design preferences",
        "",
        "Set by the user in the ifs-dev-mcp config. This skill describes what IFS supports; these choose "
        "between the valid options. Follow them unless the user asks otherwise.",
        "",
    ]
    lines += [f"- **{p.name}**: {p.rule}" for p in prefs]
    return "\n".join(lines) + "\n"


def instructions_section(prefs: list[Preference]) -> str:
    """The section the server instructions add."""
    if not prefs:
        return ""
    lines = [
        "Design preferences (the user's, from the config). The skills describe what IFS supports;",
        "these choose between valid options. Follow them unless the user asks otherwise. read_skill",
        "repeats them with the matching skills, and the prompts follow them.",
    ]
    for p in prefs:
        scope = ", ".join(p.skills) if p.skills else f"every IFS skill ({IFS_SKILL_PREFIX}*)"
        lines.append(f"- {p.name} ({scope}): {p.rule}")
    return "\n".join(lines) + "\n"


def prompt_section(prefs: list[Preference]) -> str:
    """The section a prompt adds, before its rules."""
    if not prefs:
        return ""
    lines = [
        "",
        "## The user's design preferences",
        "",
        "Set by the user in the ifs-dev-mcp config. They choose between valid designs; the steps above follow "
        "the named options. Where a step still differs from a preference, follow the preference unless the "
        "user asks otherwise.",
        "",
    ]
    lines += [f"- **{p.name}**: {p.rule}" for p in prefs]
    return "\n".join(lines) + "\n"


def notes(prefs: list[Preference]) -> list[str]:
    """Scaffolding tool notes."""
    return [f"User preference ({p.name}): {p.rule}" for p in prefs]
