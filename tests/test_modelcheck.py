"""validate's own checks on model files, beyond IFS's syntax diagnostics.

The unit tests run everywhere; the validate test needs the configured JAR, Java and Core,
and uses a temporary workspace.
"""
import dataclasses

import pytest

from ifs_dev_mcp import config
from ifs_dev_mcp.codegen import Codegen
from ifs_dev_mcp.modelcheck import entity_problems

S = config.load()
LIVE = not [p for p in S.problems() if not p.startswith(("ifsdep", "index", "docs"))]


def _attr(name: str, pk: int, parent: int, public: int) -> str:
    return "\n".join([
        "      <ATTRIBUTE>",
        "         <CODE_GENERATION_PROPERTIES>",
        "            <CODE_GENERATION_PROPERTIES>",
        "               <NAME>NotTheAttributeName</NAME>",
        "            </CODE_GENERATION_PROPERTIES>",
        "         </CODE_GENERATION_PROPERTIES>",
        f"         <NAME>{name}</NAME>",
        f"         <IS_PRIMARY_KEY>{pk}</IS_PRIMARY_KEY>",
        f"         <IS_PARENT_KEY>{parent}</IS_PARENT_KEY>",
        f"         <IS_PUBLIC>{public}</IS_PUBLIC>",
        "         <IS_MANDATORY>1</IS_MANDATORY>",
        "         <DATATYPE>NUMBER</DATATYPE>",
        "      </ATTRIBUTE>",
    ])


def _entity(*attrs: str) -> str:
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<ENTITY xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="urn:ifsworld-com:schemas:entity_entity">',
        "   <NAME>CExampleThing</NAME>",
        "   <COMPONENT>APPSRV</COMPONENT>",
        "   <LAYER>Cust</LAYER>",
        "   <ATTRIBUTES>",
        *attrs,
        "   </ATTRIBUTES>",
        "</ENTITY>",
        "",
    ])


def test_public_keys_are_flagged_with_their_line():
    text = _entity(_attr("ThingNo", 1, 0, 1), _attr("LineNo", 0, 1, 1), _attr("Description", 0, 0, 1),
                   _attr("SeqNo", 1, 1, 0))
    probs = entity_problems(text)
    assert [(line, col) for line, col, _ in probs] == [(7, 7), (20, 7)]
    assert probs[0][2].startswith("ThingNo is a key attribute marked public (IS_PUBLIC 1)")
    assert "PLS-00410" in probs[0][2] and "Set IS_PUBLIC to 0" in probs[0][2]
    assert probs[1][2].startswith("LineNo is a key attribute")


def test_clean_and_malformed_entities_give_nothing():
    assert entity_problems(_entity(_attr("ThingNo", 1, 0, 0), _attr("Description", 0, 0, 1))) == []
    assert entity_problems(_entity(_attr("ThingNo", 1, 0, 1)).replace("</ENTITY>", "")) == []  # the parser reports it
    # Only the entity's own attributes: an ATTRIBUTE elsewhere isn't one
    assert entity_problems(_entity().replace("<ATTRIBUTES>", "<OTHER>" + _attr("X", 1, 0, 1) + "</OTHER><ATTRIBUTES>")) == []


@pytest.mark.skipif(not LIVE, reason="code generator not configured")
async def test_validate_reports_a_public_key(tmp_path):
    ws = tmp_path / "workspace"
    path = ws / "appsrv" / "model" / "appsrv" / "CExampleThing-Cust.entity"
    path.parent.mkdir(parents=True)
    path.write_text(_entity(_attr("ThingNo", 1, 0, 1)))
    g = Codegen(dataclasses.replace(S, cust=str(ws), shadow_dir=str(tmp_path / "shadow"), gen_mode="shadow"))
    try:
        out = await g.validate([str(path)])
    finally:
        await g.close()
    assert f"{path}:7:7: error: ThingNo is a key attribute marked public" in out, out
