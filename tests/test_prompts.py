import os
import re
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ifs_dev_mcp import preferences, prompts

ARGS = {
    "add-cust-attribute": {"entity": "CustomerOrder", "attribute": "CDeliveryNote", "purpose": "a delivery note",
                           "show_in_client": "on the order header"},
    "new-cust-entity": {"name": "CExampleThing", "component": "example", "purpose": "track things"},
    "extend-enumeration": {"enumeration": "CExampleStatus", "values": "OnHold"},
    "override-plsql-method": {"unit": "CustomerOrder", "method": "Check_Insert___", "goal": "require a note"},
    "add-cust-view-columns": {"view": "Customer_Order_Join", "columns": "c_region"},
    "override-projection-entity": {"projection": "CustomerOrderHandling", "entity": "CustomerOrder", "change": "x"},
    "new-client-page": {"component": "example", "purpose": "maintain things"},
}


async def test_prompts_render_and_name_real_tools_and_skills(isolated_env):
    # The client passes the server only a default environment: point it at the package under test.
    params = StdioServerParameters(command=sys.executable, args=["-m", "ifs_dev_mcp"], env=isolated_env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        listed = {p.name for p in (await s.list_prompts()).prompts}
        tool_list = (await s.list_tools()).tools
        tools = {t.name for t in tool_list}
        params_ = {k for t in tool_list for k in (t.input_schema or {}).get("properties", {})}
        skills_text = (await s.call_tool("list_skills", {})).content[0].text
        assert listed == set(prompts.names()) == set(ARGS)
        for name, args in ARGS.items():
            res = await s.get_prompt(name, args)
            for text in (res.messages[0].content.text, prompts.render(name, ALL_OPTIONS, show="", **args)):
                _check(name, text, tools, params_, skills_text)


def _check(name, text, tools, params_, skills_text):
    leftover = [v for v in re.findall(r"\$\w+", text) if v not in ("$IF", "$THEN", "$ELSE", "$END")]
    assert not leftover, (name, leftover)  # unfilled placeholders
    assert "Rules for every step" in text
    for tool in set(re.findall(r"`([a-z_]+)(?: [^`]*)?`", text)):
        if "_" in tool and tool.islower() and not tool.endswith("_") and tool not in preferences.KNOWN:
            assert tool in tools or tool in params_, (name, tool)
    for skill in set(re.findall(r"`(marble-[a-z-]+)` skill", text)):
        assert skill in skills_text, (name, skill)


# The named option of each known preference that differs from the prompts' default design.
ALL_OPTIONS, _ = preferences.parse({"ui_structure": "fragments", "value_lists": "lookups", "cdb": "per_entity"})


def _render(name, raw=None):
    prefs, problems = preferences.parse(raw or {})
    assert not problems
    return prompts.render(name, prefs, show="", **ARGS[name])


def test_blocks_test_known_options():
    for name in prompts.names():
        for pref, option in prompts.blocks(name):
            assert option in preferences.KNOWN[pref][1], (name, pref, option)
    assert ("ui_structure", "fragments") in prompts.blocks("new-client-page")
    assert ("value_lists", "lookups") in prompts.blocks("new-cust-entity")


def test_without_preferences_the_default_design():
    for name in prompts.names():
        text = _render(name)
        assert "<!--" not in text and "design preferences" not in text
    page = _render("new-client-page")
    assert "kind=projection name=<Name>Handling" in page and "include fragment" not in page
    assert "Enumerations first" in _render("new-cust-entity")


def test_ui_structure_fragments_adds_a_fragment_to_an_existing_client():
    page = _render("new-client-page", {"ui_structure": "fragments"})
    assert "<!--" not in page and "Handling" not in page
    assert "include fragment <Name>;" in page and "`marble-fragment`" in page
    check = next(ln for ln in page.splitlines() if ln.startswith("5. **Check it.**"))
    assert "`generate` the projection and client that include the fragment" in check
    assert "`generate` the fragment" not in check
    assert "- **ui_structure**: Prefer several fragments" in page
    assert page.index("## The user's design preferences") < page.index("## Rules for every step")
    assert "kind=projection name=<Name>Handling" in _render("new-client-page", {"ui_structure": "projections"})


def test_value_lists_lookups_and_cdb_per_entity():
    entity = _render("new-cust-entity", {"value_lists": "lookups", "cdb": "per_entity"})
    assert "Lookups first" in entity and "Enumerations first" not in entity
    assert "scaffold_entity kind=lookup" in entity
    assert "one `.cdb` per entity change" in entity and "pass them together in `entities`" not in entity
    attribute = _render("add-cust-attribute", {"value_lists": "lookups"})
    assert "LOOKUP(<Lookup>)" in attribute and attribute.count("2. **Entity.**") == 1
    assert "the column goes into that file's block" in attribute
    assert "LOOKUP(<Lookup>)" not in _render("add-cust-attribute")


def test_prompts_list_only_the_preferences_for_their_skills():
    raw = {"value_lists": "Always a lookup.", "history": "Newest first.",
           "notes": {"rule": "Use callouts.", "skills": ["obsidian-markdown"]}}
    entity = _render("new-cust-entity", raw)
    assert "Enumerations first" in entity  # the user's own words pick no steps
    assert "- **value_lists**: Always a lookup." in entity and "- **history**: Newest first." in entity
    assert "notes" not in entity
    page = _render("new-client-page", raw)
    assert "value_lists" not in page and "- **history**" in page


async def test_server_prompts_follow_the_configured_preferences(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('[preferences]\nui_structure = "fragments"\n', "utf-8")
    src = str(Path(prompts.__file__).parents[2])
    env = {**os.environ, "PYTHONPATH": src, "IFS_DEV_MCP_CONFIG": str(cfg)}
    params = StdioServerParameters(command=sys.executable, args=["-m", "ifs_dev_mcp"], env=env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        text = (await s.get_prompt("new-client-page", ARGS["new-client-page"])).messages[0].content.text
    assert "include fragment <Name>;" in text and "- **ui_structure**" in text
