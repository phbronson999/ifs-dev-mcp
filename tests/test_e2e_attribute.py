"""End to end over MCP: add a Cust attribute to a Core entity and carry it to the client.

Runs the server as an agent would (stdio, real tools) against a scratch project: an empty
workspace next to its own build/gen, in-place mode. Every file is started from a scaffold,
validated and generated, and the attribute must reach the table script, the projection
metadata and the client metadata. Skipped when the code generator isn't configured.
"""
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ifs_dev_mcp import config

S = config.load()
pytestmark = [pytest.mark.live, pytest.mark.skipif(
    bool([p for p in S.problems() if not p.startswith(("ifsdep", "index", "docs"))]),
    reason="code generator not configured",
)]

ATTR = "CDeliveryNote"


async def _call(s, tool, **args) -> str:
    res = await s.call_tool(tool, args)
    text = res.content[0].text
    assert not res.is_error, text
    return text


def _insert(path: Path, before: str, snippet: str) -> None:
    text = path.read_text("utf-8")
    i = text.rindex(before)
    path.write_bytes((text[:i] + snippet.replace("\r\n", "\n").replace("\n", "\r\n") + "\r\n" + text[i:]).encode())


def _clean(out: str) -> None:
    assert "Errors:" not in out and not out.startswith("Not generated") and "Generated 0" not in out, out


def _grep_gen(gen: Path, needle: str, suffixes: tuple[str, ...]) -> list[Path]:
    return [p for p in gen.rglob("*") if p.is_file() and p.name.endswith(suffixes) and needle in p.read_text("utf-8", errors="replace")]


async def test_add_cust_attribute_from_entity_to_client(tmp_path, isolated_env):
    ws = tmp_path / "workspace"
    ws.mkdir()
    gen = tmp_path / "build" / "gen"
    env = {**isolated_env, "IFS_DEV_MCP_CUST": str(ws), "IFS_DEV_MCP_GEN_MODE": "in-place"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "ifs_dev_mcp"], env=env)
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()

        # The prompt an agent would follow.
        steps = (await s.get_prompt("add-cust-attribute", {
            "entity": "CustomerOrder", "attribute": ATTR, "purpose": "a free-text delivery note",
            "show_in_client": "on the order header group",
        })).messages[0].content.text
        assert "scaffold_attribute" in steps

        # 1-3. Entity: scaffold, add the attribute, validate, generate.
        out = await _call(s, "scaffold_cust_file", kind="entity", name="CustomerOrder", write=True)
        entity = ws / "order" / "model" / "order" / "CustomerOrder-Cust.entity"
        assert out.startswith(f"Wrote {entity}")
        attr = await _call(s, "scaffold_attribute", name=ATTR, datatype="TEXT", flags="A-IUL", length=2000,
                           properties={"LABEL_TEXT": "Delivery Note"})
        _insert(entity, "</ENTITY>", f"   <ATTRIBUTES>\n{attr}\n   </ATTRIBUTES>")
        assert "no syntax errors" in await _call(s, "validate", paths=[str(entity)])
        _clean(await _call(s, "generate_diff", path=str(entity)))
        assert _grep_gen(gen, "C_DELIVERY_NOTE", (".cre",)), "column missing from the table script"
        assert _grep_gen(gen, "Get_C_Delivery_Note", (".api",)), "no Get_ function"

        # 4. Projection: a projection entity exposes entity attributes automatically; override
        # it to change the label, as an agent would to adjust the attribute.
        out = await _call(s, "scaffold_cust_file", kind="projection", name="CustomerOrderHandling", write=True)
        proj = ws / "order" / "model" / "order" / "CustomerOrderHandling-Cust.projection"
        assert proj.is_file(), out
        _insert(proj, "---------------------------------- QUERIES", "\n".join([
            "@Override",
            "entity CustomerOrder {",
            f"   attribute {ATTR} Text {{",
            '      label = "Delivery Note";',
            "   }",
            "}",
            "",
        ]))
        assert "no syntax errors" in await _call(s, "validate", paths=[str(proj)])
        _clean(await _call(s, "generate", path=str(proj)))
        assert _grep_gen(gen, ATTR, (".json", ".svc", ".plsvc")), "attribute missing from the projection output"

        # 5. Client: show it in the header group.
        out = await _call(s, "scaffold_cust_file", kind="client", name="CustomerOrder", write=True)
        client = ws / "order" / "model" / "order" / "CustomerOrder-Cust.client"
        assert client.is_file(), out
        _insert(client, "----------------------------------- LISTS", "\n".join([
            "@Override",
            "group CustomerOrderGroup for CustomerOrder {",
            f"   field {ATTR};",
            "}",
            "",
        ]))
        assert "no syntax errors" in await _call(s, "validate", paths=[str(client)])
        _clean(await _call(s, "generate", path=str(client)))
        assert _grep_gen(gen, ATTR, (".json", ".client")), "attribute missing from the client output"

        # Nothing escaped the scratch project.
        assert not (Path(S.core).parent / "build").exists()
