"""Scaffolds must generate cleanly with IFS's own generator.

Unit tests for the XML snippets run everywhere; the generation tests need the configured
JAR, Java and Core, and use a temporary workspace (the real one is never touched).
"""
import dataclasses
import os

import pytest

from ifs_dev_mcp import config
from ifs_dev_mcp.codegen import Codegen
from ifs_dev_mcp.scaffold import Scaffold, ScaffoldError, attribute_xml, find_methods, parse_flags, reference_xml

S = config.load()
LIVE = not [p for p in S.problems() if not p.startswith(("ifsdep", "index", "docs"))]
live = pytest.mark.skipif(not LIVE, reason="code generator not configured")


# -- snippets --

def test_flags_match_the_skill_table():
    assert parse_flags("KMI-L") == dict(IS_PRIMARY_KEY=1, IS_PARENT_KEY=0, IS_MANDATORY=1, IS_SERVER_GENERATED=0,
                                        IS_UPDATE_ALLOWED=0, IS_UPDATE_ALLOWED_IF_NULL=0, IS_DEFAULT_LOV=1)
    assert parse_flags("A-IN-")["IS_UPDATE_ALLOWED_IF_NULL"] == 1
    assert parse_flags("A----")["IS_SERVER_GENERATED"] == 1
    assert parse_flags("P----")["IS_PARENT_KEY"] == 1
    with pytest.raises(ScaffoldError):
        parse_flags("AMX--")


def test_attribute_element_order():
    x = attribute_xml("CNote", "text", "A-IUL", length=200, properties={"LABEL_TEXT": "Note & More"})
    tags = [ln.strip().split(">")[0] + ">" for ln in x.splitlines()]
    assert tags.index("<CODE_GENERATION_PROPERTIES>") < tags.index("<NAME>") < tags.index("<IS_PRIMARY_KEY>")
    assert tags.index("<IS_DERIVED>") < tags.index("<DATATYPE>") < tags.index("<LENGTH>")
    assert "Note &amp; More" in x
    with pytest.raises(ScaffoldError):
        attribute_xml("X", "VARCHAR2", length=10)
    with pytest.raises(ScaffoldError):
        attribute_xml("X", "TEXT")


def test_reference_keys_list_only_when_names_differ():
    assert "DB_REFERENCE_KEYS" not in reference_xml("SiteRef", "Site", ["Contract"])
    x = reference_xml("CSalesmanRef", "PersonInfo", ["SalesmanCode"], ["PersonId"], use=[("Name", "CSalesmanName")])
    assert "<KEYS_LIST>&quot;SalesmanCode-&gt;PersonId&quot;</KEYS_LIST>" in x
    assert "<COLUMN_ALIAS>CSalesmanName</COLUMN_ALIAS>" in x


def test_find_methods_reads_signature_and_params():
    src = """-------------------- LU SPECIFIC IMPLEMENTATION METHODS ---------------------

PROCEDURE Spec___ (a_ IN VARCHAR2 );

@Override
FUNCTION Get_It___ (
   a_ IN VARCHAR2,
   b_ IN NUMBER DEFAULT NULL ) RETURN NUMBER
IS
BEGIN
   RETURN 1;
END Get_It___;
"""
    [m] = find_methods(src, "get_it___")
    assert m.params == ["a_", "b_"] and m.is_function
    assert m.section == "LU SPECIFIC IMPLEMENTATION METHODS"
    assert find_methods(src, "Spec___") == []  # declarations without a body are skipped
    [s] = find_methods(src, "Spec___", specs=True)
    assert not s.body and s.signature == "PROCEDURE Spec___ (a_ IN VARCHAR2 )" and s.params == ["a_"]


CUST_BASE = """-------------------- BASE METHODS -------------------------------------------

PROCEDURE Forward___ (
   a_ IN VARCHAR2 );

PROCEDURE Insert___ (
   objid_      OUT    VARCHAR2,
   newrec_     IN OUT c_example_thing_tab%ROWTYPE,
   attr_       IN OUT VARCHAR2 )
IS
BEGIN
   Forward___(attr_);
END Insert___;

PROCEDURE Forward___ (
   a_ IN VARCHAR2 )
IS
BEGIN
   NULL;
END Forward___;

-------------------- FINITE STATE MACHINE -----------------------------------

-- Enter_Open___
--    Execute the EnterOpen action within the finite state machine.
PROCEDURE Enter_Open___ (
   rec_  IN OUT c_example_thing_tab%ROWTYPE,
   attr_ IN OUT VARCHAR2 );


-- Is_Ready___
--    Evaluates the IsReady condition within the finite state machine.
FUNCTION Is_Ready___ (
   rec_  IN     c_example_thing_tab%ROWTYPE ) RETURN BOOLEAN;
"""


async def test_cust_only_entity_signatures_come_from_its_generated_base(tmp_path):
    ws = tmp_path / "workspace"
    s = dataclasses.replace(S, core=str(tmp_path / "no-core"), cust=str(ws), shadow_dir=str(tmp_path / "shadow"),
                            gen_mode="shadow")
    sc = Scaffold(s)
    model = ws / "appsrv" / "model" / "appsrv" / "CExampleThing-Cust.entity"
    model.parent.mkdir(parents=True)
    model.write_text("<ENTITY/>")

    # Not generated yet: say so, instead of "check the name"
    r = await sc.file("plsql", "CExampleThing", component="APPSRV", overrides=["Insert___"])
    assert "CExampleThing-Base.plsql isn't generated yet: run generate on CExampleThing-Cust.entity first" in r["notes"][0]
    assert "@Override" not in r["text"]
    r = await sc.file("plsql", "CExampleThing", component="APPSRV")
    assert any("isn't generated yet" in n for n in r["notes"]), r["notes"]

    base = s.gen_root / "db" / "appsrv" / "database" / "appsrv" / "CExampleThing-Base.plsql"
    base.parent.mkdir(parents=True)
    base.write_text(CUST_BASE)
    r = await sc.file("plsql", "CExampleThing", component="APPSRV", overrides=["Insert___", "Enter_Open___"])
    text, notes = r["text"], "\n".join(r["notes"])
    assert "@Override\nPROCEDURE Insert___ (" in text and "   super(objid_, newrec_, attr_);" in text
    assert f"Insert___: signature copied from generated {base}:" in notes
    # Declared without a body: implemented, not overridden
    assert "@Override\nPROCEDURE Enter_Open___" not in text
    assert "PROCEDURE Enter_Open___ (\n   rec_  IN OUT c_example_thing_tab%ROWTYPE,\n   attr_ IN OUT VARCHAR2 )\nIS\nBEGIN\n   NULL;\nEND Enter_Open___;" in text
    assert "Enter_Open___: declared without a body" in notes
    # The other body-less declaration is added without being asked; a forward declaration isn't
    assert "RETURN BOOLEAN\nIS\nBEGIN\n   RETURN NULL;\nEND Is_Ready___;" in text and "Is_Ready___ without a body" in notes
    assert text.count("Enter_Open___ (") == 1 and "Forward___" not in text
    impl = text.index("LU SPECIFIC IMPLEMENTATION METHODS")
    assert impl < text.index("PROCEDURE Insert___") and impl < text.index("FUNCTION Is_Ready___")
    assert text.index("FUNCTION Is_Ready___") < text.index("LU SPECIFIC PRIVATE METHODS")

    # Already implemented in the workspace file: not added again
    path = r["path"]
    path.parent.mkdir(parents=True)
    path.write_text(text)
    r = await sc.file("plsql", "CExampleThing", component="APPSRV", overrides=["Check_Delete___"])
    assert "Is_Ready___" not in r["text"] and "Enter_Open___" not in r["text"]
    # Unknown method: check the name, or regenerate if the base is older than the model
    assert "Check_Delete___: not found in Core or the generated base" in "\n".join(r["notes"]), r["notes"]
    os.utime(base, (1, 1))
    r = await sc.file("plsql", "CExampleThing", component="APPSRV", overrides=["Check_Delete___"])
    assert "which is older than CExampleThing-Cust.entity: run generate" in "\n".join(r["notes"]), r["notes"]


async def test_history_line_uses_the_configured_sign(tmp_path):
    ws = tmp_path / "workspace"
    base = dataclasses.replace(S, cust=str(ws), core="")
    r = await Scaffold(dataclasses.replace(base, sign="JoDoe")).file("views", "CExampleThing", component="APPSRV")
    assert any(ln.endswith("  JoDoe   <describe the change>") for ln in r["text"].splitlines()), r["text"]
    assert not any("Replace SIGN" in n for n in r["notes"])
    r = await Scaffold(dataclasses.replace(base, sign="")).file("views", "CExampleThing", component="APPSRV")
    assert any(ln.endswith("  SIGN    <describe the change>") for ln in r["text"].splitlines()), r["text"]
    assert any("Replace SIGN" in n for n in r["notes"])


# -- generation --

@pytest.fixture
async def env(tmp_path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    s = dataclasses.replace(S, cust=str(ws), shadow_dir=str(tmp_path / "shadow"), gen_mode="shadow")
    g = Codegen(s)
    yield Scaffold(s), g
    await g.close()


async def _generate_clean(g, path):
    out = await g.generate(str(path))
    assert not out.startswith("Not generated") and "Errors:" not in out, out
    assert "Generated 0 file(s)" not in out, out
    return out


def _write(sc, r):
    if r["companion"]:
        sc.write(*r["companion"])
    sc.write(r["path"], r["text"])


def _insert(text: str, before: str, snippet: str) -> str:
    i = text.rindex(before)
    return text[:i] + snippet + "\n" + text[i:]


@live
async def test_extend_core_entity_with_attribute_and_reference(env):
    sc, g = env
    r = await sc.file("entity", "CustomerOrder")
    assert r["extends"] and r["path"].name == "CustomerOrder-Cust.entity"
    attrs = "\n".join([
        "   <ATTRIBUTES>",
        attribute_xml("CDeliveryNote", "TEXT", "A-IU-", length=2000),
        attribute_xml("CSalesmanName", "TEXT", "A----", length=100, derived=True),
        "   </ATTRIBUTES>",
        "   <ASSOCIATIONS>",
        reference_xml("CSalesmanRef", "PersonInfo", ["SalesmanCode"], ["PersonId"], use=[("Name", "CSalesmanName")],
                      delete_behaviour="NOCHECK"),
        "   </ASSOCIATIONS>",
    ])
    sc.write(r["path"], _insert(r["text"], "</ENTITY>", attrs))
    await _generate_clean(g, r["path"])

    # The .cdb adds only the new stored column to the Core table (not the derived one).
    c = await sc.cdb("CustomerOrder", "Delivery note")
    assert c["path"].name.endswith("_DeliveryNote_Order.cdb") and c["path"].parent.name == "database"
    text = c["text"]
    assert "table_name_ VARCHAR2(30) := 'CUSTOMER_ORDER_TAB';" in text
    assert "Set_Table_Column(columns_, 'C_DELIVERY_NOTE', 'VARCHAR2(2000)', 'Y');" in text
    assert text.count("Set_Table_Column(") == 1, text
    assert "Create_Or_Replace_Table" in text and "INDEX DEFINITIONS" not in text
    assert "--  Module : ORDER" in text and "Template Version 2.6" in text
    sc.write(c["path"], text)
    # Once a .cdb creates it, a new script has nothing to add.
    again = await sc.cdb("CustomerOrder")
    assert again["text"] is None and any(c["path"].name in n for n in again["notes"]), again["notes"]


@live
async def test_new_entity_enumeration_and_utility(env):
    sc, g = env
    r = await sc.file("enumeration", "CExampleStatus", component="APPSRV")
    values = "      <VALUE>\n         <NAME>NotStarted</NAME>\n      </VALUE>"
    sc.write(r["path"], _insert(r["text"], "   </VALUES>", values))
    await _generate_clean(g, r["path"])

    r = await sc.file("entity", "CExampleThing", component="APPSRV")
    assert not r["extends"]
    body = "\n".join([
        "   <ATTRIBUTES>",
        attribute_xml("ThingNo", "NUMBER", "KMI-L"),
        attribute_xml("Description", "TEXT", "AMIUL", length=100),
        attribute_xml("Status", "ENUMERATION", "A-IU-", enumeration="CExampleStatus"),
        attribute_xml("Contract", "TEXT", "AMI-L", length=5, format="UPPERCASE"),
        "   </ATTRIBUTES>",
        "   <ASSOCIATIONS>",
        reference_xml("ContractRef", "Site", ["Contract"]),
        "   </ASSOCIATIONS>",
    ])
    sc.write(r["path"], _insert(r["text"], "</ENTITY>", body))
    await _generate_clean(g, r["path"])

    # Override stubs for a new Cust entity come from its own generated base.
    p = await sc.file("plsql", "CExampleThing", component="APPSRV",
                      overrides=["Insert___", "Check_Update___", "Check_Delete___"])
    assert p["text"].count("@Override") == 3, p["notes"]
    assert sum("signature copied from generated" in n for n in p["notes"]) == 3, p["notes"]
    _write(sc, p)
    await _generate_clean(g, p["path"])

    # A new entity's .cdb is its whole table, with keys.
    c = await sc.cdb("CExampleThing")
    text = c["text"]
    assert c["path"].name.endswith("_CExampleThing_Appsrv.cdb")
    for col in ("THING_NO", "DESCRIPTION", "STATUS", "CONTRACT", "ROWVERSION", "ROWKEY"):
        assert f"'{col}'" in text, col
    assert "C_EXAMPLE_THING_PK" in text and "C_EXAMPLE_THING_RK" in text and "INDEX DEFINITIONS" in text

    r = await sc.file("utility", "CExampleUtil", component="APPSRV")
    sc.write(r["path"], r["text"])
    await _generate_clean(g, r["path"])


@live
async def test_plsql_override_stubs_from_core_and_generated_base(env):
    sc, g = env
    r = await sc.file("plsql", "CustomerOrder", overrides=["Check_Insert___", "Insert___"])
    assert "signature copied from Core" in "\n".join(r["notes"])
    assert r["text"].index("LU SPECIFIC IMPLEMENTATION METHODS") < r["text"].index("@Override")
    assert r["companion"][0].name == "CustomerOrder-Cust.entity"
    _write(sc, r)
    await _generate_clean(g, r["path"])

    # TechnicalClass's Core .plsql doesn't override Check_Insert___: the signature comes
    # from IFS's generated base.
    r = await sc.file("plsql", "TechnicalClass", overrides=["Check_Insert___"])
    assert any("generated TechnicalClass-Base.plsql" in n for n in r["notes"]), r["notes"]
    _write(sc, r)
    await _generate_clean(g, r["path"])


@live
async def test_views_storage_projection_client_headers(env):
    sc, g = env
    for kind, name in (("views", "CustomerOrder"), ("storage", "CustomerOrder")):
        r = await sc.file(kind, name)
        _write(sc, r)
    await _generate_clean(g, sc._cust_path("ORDER", "CustomerOrder", "views"))
    for kind, name in (("projection", "CustomerOrderHandling"), ("client", "CustomerOrder")):
        r = await sc.file(kind, name)
        assert r["extends"]
        sc.write(r["path"], r["text"])
        assert "no syntax errors" in await g.validate([str(r["path"])])


@live
def test_missing_model_file_is_named(tmp_path):
    ws = tmp_path / "workspace"
    sc = Scaffold(dataclasses.replace(S, cust=str(ws)))
    db = ws / "order" / "source" / "order" / "database"
    db.mkdir(parents=True)
    src = db / "CustomerOrder-Cust.plsql"
    src.write_text("layer Cust;\n")
    m = sc.missing_model(src)
    assert m["path"] == ws / "order" / "model" / "order" / "CustomerOrder-Cust.entity"
    assert "<LAYER>Cust</LAYER>" in m["text"] and "<COMPONENT>ORDER</COMPONENT>" in m["text"]
    sc.write(m["path"], m["text"])
    assert sc.missing_model(src) is None
    # A new Cust unit: either model kind would do, and there's no Core text to offer
    new = db / "CExampleThing-Cust.views"
    new.write_text("layer Cust;\n")
    m = sc.missing_model(new)
    assert m["path"] is None and [p.suffix for p in m["candidates"]] == [".entity", ".utility"]
    # Model files and files outside source/<comp>/database aren't checked
    assert sc.missing_model(m["candidates"][0]) is None
    assert sc.missing_model(tmp_path / "CustomerOrder-Cust.plsql") is None
