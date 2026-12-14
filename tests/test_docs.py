from pathlib import Path

from ifs_dev_mcp.config import Settings
from ifs_dev_mcp.docs import Docs


def make_vault(tmp_path: Path) -> Docs:
    (tmp_path / "Marble").mkdir()
    (tmp_path / "Marble" / "Entity.md").write_text(
        "---\ntags:\n  - ifs-marble/projection\naliases: [Projection Entity]\n---\n"
        "# Entity\nAn entity maps to a Logical Unit.\n\n## Override\nUse @Override entity CustomerOrder.\n\n## Other\nx\n",
        "utf-8",
    )
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Projects" / "Secret.md").write_text("# Secret\nentity entity entity", "utf-8")
    skill = tmp_path / ".claude" / "skills" / "marble-client"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: marble-client\ndescription: Write .client files\n---\nbody", "utf-8")
    return Docs(Settings(docs=str(tmp_path)))


def test_search_ranks_and_excludes(tmp_path):
    d = make_vault(tmp_path)
    out = d.search("override entity")
    assert "Marble/Entity.md" in out
    assert "Secret" not in out
    assert "tags: ifs-marble/projection" in out


def test_camel_case_split(tmp_path):
    d = make_vault(tmp_path)
    assert "Entity.md" in d.search("customer order")


def test_read_by_alias_and_heading(tmp_path):
    d = make_vault(tmp_path)
    out = d.read("[[Projection Entity]]", heading="Override")
    assert "@Override entity CustomerOrder" in out
    assert "## Other" not in out
    assert "No heading" in d.read("Entity", heading="Nope")


def test_skills(tmp_path):
    d = make_vault(tmp_path)
    assert "marble-client: Write .client files" in d.skills_summary()
    assert d.read_skill("marble-client").endswith("body")
    assert "No file" in d.read_skill("marble-client", "../../../Marble/Entity.md")
