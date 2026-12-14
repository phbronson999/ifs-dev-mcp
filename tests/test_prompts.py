import re
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ifs_dev_mcp import prompts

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


async def test_prompts_render_and_name_real_tools_and_skills():
    params = StdioServerParameters(command=sys.executable, args=["-m", "ifs_dev_mcp"])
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
            text = res.messages[0].content.text
            leftover = [v for v in re.findall(r"\$\w+", text) if v not in ("$IF", "$THEN", "$ELSE", "$END")]
            assert not leftover, (name, leftover)  # unfilled placeholders
            assert "Rules for every step" in text
            for tool in set(re.findall(r"`([a-z_]+)(?: [^`]*)?`", text)):
                if "_" in tool and tool.islower() and not tool.endswith("_"):
                    assert tool in tools or tool in params_, (name, tool)
            for skill in set(re.findall(r"`(marble-[a-z-]+)` skill", text)):
                assert skill in skills_text, (name, skill)
