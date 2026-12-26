import dataclasses
import re
import tomllib
from pathlib import Path

from ifs_dev_mcp import config, preferences
from ifs_dev_mcp.config import Settings
from ifs_dev_mcp.docs import Docs
from ifs_dev_mcp.scaffold import Scaffold

RAW = {
    "ui_structure": "fragments",
    "value_lists": "Always a lookup.",
    "history": "Date history lines MMDDYY, newest first.",
    "naming": {"rule": "Prefix Cust pages with C.", "skills": ["marble-client"]},
}


def test_parse_named_options_rules_and_tables():
    prefs, problems = preferences.parse(RAW)
    assert not problems
    by = {p.name: p for p in prefs}
    assert by["ui_structure"].rule.startswith("Prefer several fragments")
    assert "marble-fragment" in by["ui_structure"].skills
    assert by["value_lists"].rule == "Always a lookup."  # not a named option: the user's own words
    assert by["ui_structure"].option == "fragments" and by["value_lists"].option is None
    assert by["value_lists"].skills == ("marble-entity", "marble-enumeration")
    assert by["history"].skills == ()  # unknown name: every IFS skill
    assert by["naming"].skills == ("marble-client",)


def test_parse_reports_bad_entries():
    prefs, problems = preferences.parse({"a": 3, "b": {"skills": ["marble-client"]}, "c": "", "d": "ok"})
    assert [p.name for p in prefs] == ["d"]
    assert len(problems) == 3 and all(p.startswith("preferences.") for p in problems)


def test_matching():
    prefs, _ = preferences.parse(RAW)
    assert [p.name for p in preferences.for_skill(prefs, "marble-client")] == ["ui_structure", "history", "naming"]
    assert [p.name for p in preferences.for_kind(prefs, "enumeration")] == ["value_lists", "history"]
    assert [p.name for p in preferences.for_kind(prefs, "cdb")] == ["history"]
    assert preferences.skill_section([]) == preferences.instructions_section([]) == ""
    assert "- ui_structure (marble-client, marble-projection, marble-fragment):" in preferences.instructions_section(prefs)
    assert "- history (every IFS skill (marble-*)):" in preferences.instructions_section(prefs)


def test_preference_without_skills_goes_with_ifs_skills_only():
    prefs, _ = preferences.parse({**RAW, "notes": {"rule": "Use callouts.", "skills": ["obsidian-markdown"]}})
    assert [p.name for p in preferences.for_skill(prefs, "marble-plsql")] == ["history"]
    assert [p.name for p in preferences.for_skill(prefs, "obsidian-markdown")] == ["notes"]
    assert preferences.for_skill(prefs, "defuddle") == []


def test_read_skill_appends_matching_preferences(tmp_path):
    skill = tmp_path / ".claude" / "skills" / "marble-client"
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: marble-client\ndescription: x\n---\nbody\n", "utf-8")
    (skill / "references" / "more.md").write_text("more", "utf-8")
    other = tmp_path / ".claude" / "skills" / "marble-entity"
    other.mkdir()
    (other / "SKILL.md").write_text("entity body", "utf-8")
    d = Docs(Settings(docs=str(tmp_path), preferences=RAW))
    text = d.read_skill("marble-client")
    assert text.startswith("---\nname: marble-client")
    assert "body\n\n## User design preferences" in text
    assert "**ui_structure**: Prefer several fragments" in text and "**naming**" in text
    assert "value_lists" not in text
    assert d.read_skill("marble-client", "references/more.md") == "more"
    assert "value_lists" in d.read_skill("marble-entity") and "ui_structure" not in d.read_skill("marble-entity")
    assert d.read_skill("marble-client").count("## User design preferences") == 1
    vault = tmp_path / ".claude" / "skills" / "obsidian-markdown"
    vault.mkdir()
    (vault / "SKILL.md").write_text("markdown body\n", "utf-8")
    assert d.read_skill("obsidian-markdown") == "markdown body\n"
    assert Docs(Settings(docs=str(tmp_path))).read_skill("marble-client") == "---\nname: marble-client\ndescription: x\n---\nbody\n"


def test_scaffold_notes():
    s = Scaffold(Settings(preferences=RAW))
    notes = s._preference_notes("projection")
    assert notes[0].startswith("User preference (ui_structure): Prefer several fragments")
    assert not any("value_lists" in n for n in notes)
    assert Scaffold(Settings())._preference_notes("client") == []


def test_config_reads_preferences_table(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    cfg.write_text('gen_mode = "shadow"\n\n[preferences]\nui_structure = "fragments"\n', "utf-8")
    monkeypatch.setenv("IFS_DEV_MCP_CONFIG", str(cfg))
    monkeypatch.setenv("IFS_DEV_MCP_PREFERENCES", "ignored")
    s = config.load()
    assert s.gen_mode == "shadow"
    assert s.preferences == {"ui_structure": "fragments"}


def test_example_config_preferences_parse():
    text = (Path(__file__).parent.parent / "config.example.toml").read_text("utf-8")
    block = text[text.index("# [preferences]"):]
    toml = re.sub(r"^# ", "", block, flags=re.M)
    prefs, problems = preferences.parse(tomllib.loads(toml)["preferences"])
    assert not problems
    assert [p.name for p in prefs] == ["ui_structure", "value_lists", "cdb", "history"]
    assert prefs[0].rule != "fragments" and prefs[1].rule != "lookups" and prefs[2].rule != "per_feature"


def test_option_names_match_without_regard_to_case():
    prefs, problems = preferences.parse({"value_lists": " Lookups ", "ui_structure": "FRAGMENTS"})
    assert not problems
    by = {p.name: p for p in prefs}
    assert by["value_lists"].option == "lookups" and by["value_lists"].rule.startswith("Prefer a lookup entity")
    assert by["ui_structure"].option == "fragments"
    sc = Scaffold(dataclasses.replace(config.load(), preferences={"value_lists": "Lookups"}))
    assert sc._prefers_lookups()
