"""Scaffolds must generate cleanly with IFS's own generator.

Unit tests for the XML snippets run everywhere; the generation tests need the configured
JAR, Java and Core, and use a temporary workspace (the real one is never touched).
"""
import dataclasses
import os
import re

import pytest

from ifs_dev_mcp import cdb, config
from ifs_dev_mcp.codegen import Codegen
from ifs_dev_mcp.scaffold import (Scaffold, ScaffoldError, _parents_first, _references, attribute_xml,
                                  custom_delete_methods, custom_delete_note, custom_delete_stub,
                                  entity_additions, entity_xml, find_methods, parse_flags, parse_type, reference_xml,
                                  use_pairs)

# The user's preferences and sign would change what the tools write (see conftest).
S = dataclasses.replace(config.load(), preferences={}, sign="")
LIVE = not [p for p in S.problems() if not p.startswith(("ifsdep", "index", "docs"))]
_needs_generator = pytest.mark.skipif(not LIVE, reason="code generator not configured")


def live(test):
    return pytest.mark.live(_needs_generator(test))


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



def test_reference_options_custom_delete_alias_view_reference_label():
    x = reference_xml("CompanyRef", "Company", ["Company in ContractRef"], view_reference=True,
                      delete_behaviour="customlist", delete_custom=["Check_Company_Delete__", ""],
                      use=[("Name", "CompanyName", "Company Name")])
    t = _tags(x)
    assert t.index("<IS_VIEW_REFERENCE>") < t.index("<DELETE_BEHAVIOUR>") < t.index("<DELETE_BEHAVIOUR_CUSTOM>") < t.index("<TO_ENTITY>")
    assert "<IS_VIEW_REFERENCE>1</IS_VIEW_REFERENCE>" in x
    assert "<DELETE_BEHAVIOUR_CUSTOM>(Check_Company_Delete__,)</DELETE_BEHAVIOUR_CUSTOM>" in x
    assert "<NAME>Company</NAME>\n               <REFERENCE_ALIAS>ContractRef</REFERENCE_ALIAS>" in x
    assert "<COLUMN_ALIAS>CompanyName</COLUMN_ALIAS>\n               <NAME_OF_LABEL>&quot;Company Name&quot;</NAME_OF_LABEL>" in x
    assert "<DELETE_BEHAVIOUR_CUSTOM>(,Remove_Things__)</DELETE_BEHAVIOUR_CUSTOM>" in reference_xml(
        "SiteRef", "Site", ["Contract"], delete_behaviour="CUSTOM", delete_custom=["", "Remove_Things__"])
    # the key's own name goes into DB_REFERENCE_KEYS, without "in OtherRef"
    assert "&quot;Comp-&gt;Company&quot;" in reference_xml("CompanyRef", "Company", ["Comp in ContractRef"], ["Company"])
    for kwargs, msg in [
        ({"delete_behaviour": "CUSTOM"}, "needs delete_custom"),
        ({"delete_behaviour": "CUSTOM", "delete_custom": ["", ""]}, "needs delete_custom"),
        ({"delete_behaviour": "CUSTOM", "delete_custom": ["Check X"]}, "needs delete_custom"),
        ({"delete_behaviour": "CUSTOM", "delete_custom": ["Check X", ""]}, "isn't a method name"),
        ({"delete_behaviour": "NOCHECK", "delete_custom": ["Check__", ""]}, "goes with"),
        ({"delete_behaviour": "CUSTOM", "delete_custom": ["Check_Site_Delete___", ""]}, "ends in ___"),
        ({"delete_behaviour": "CUSTOMLIST", "delete_custom": ["", "Remove_Things___"]}, "ends in ___"),
    ]:
        with pytest.raises(ScaffoldError, match=msg):
            reference_xml("SiteRef", "Site", ["Contract"], **kwargs)
    with pytest.raises(ScaffoldError, match="OtherRef"):
        reference_xml("SiteRef", "Site", ["Contract of SiteRef"])
    with pytest.raises(ScaffoldError, match="use_labels needs one entry"):
        use_pairs(["Name"], None, ["A", "B"])


def test_custom_delete_methods_stubs_and_notes():
    x = reference_xml("CompanyRef", "Company", ["Company", "Contract in SiteRef"], delete_behaviour="CUSTOMLIST",
                      delete_custom=["Check_Company_Delete__", "Remove_For_Company__"])
    check, remove = custom_delete_methods(x)
    assert (check.method, check.check, remove.method, remove.check) == ("Check_Company_Delete__", True, "Remove_For_Company__", False)
    assert check.keys == ["Company", "Contract"] and check.to_entity == "Company"
    assert custom_delete_stub(check) == ("PROCEDURE Check_Company_Delete__ (\n   company_  IN VARCHAR2,\n"
                                         "   contract_ IN VARCHAR2 )\nIS\nBEGIN\n   NULL;\nEND Check_Company_Delete__;")
    [note] = custom_delete_note(x)
    assert "Check_Company_Delete__ and Remove_For_Company__" in note and "CUSTOMLIST" in note
    # CUSTOM passes the keys as one string; a name written with a space after the comma still reads
    x = reference_xml("SiteRef", "Site", ["Contract"], delete_behaviour="CUSTOM", delete_custom=["", "Remove_Things__"])
    [remove] = custom_delete_methods(x.replace("(,", "(, "))
    assert "PROCEDURE Remove_Things__ (\n   key_list_ IN VARCHAR2 )" in custom_delete_stub(remove)
    assert custom_delete_methods(reference_xml("SiteRef", "Site", ["Contract"], delete_behaviour="NOCHECK")) == []
    _, notes = entity_xml("CExampleThing", "EXAMPLE", THING, [dict(SITE_REF, delete_behaviour="CUSTOM",
                                                                   delete_custom=["Check_Site_Delete__", ""])])
    assert any("Check_Site_Delete__" in n for n in notes), notes


def _tags(x: str) -> list[str]:
    return [ln.strip().split(">")[0] + ">" for ln in x.splitlines()]


def test_keys_are_never_public():
    assert "<IS_PUBLIC>0</IS_PUBLIC>" in attribute_xml("ThingNo", "NUMBER", "KMI-L")
    assert "<IS_PUBLIC>0</IS_PUBLIC>" in attribute_xml("ParentNo", "NUMBER", "PMI--")
    assert "<IS_PUBLIC>1</IS_PUBLIC>" in attribute_xml("Note", "TEXT", "A-IU-", length=10)
    assert "<IS_PUBLIC>0</IS_PUBLIC>" in attribute_xml("Note", "TEXT", "A-IU-", length=10, public=False)
    with pytest.raises(ScaffoldError, match="PLS-00410"):
        attribute_xml("ThingNo", "NUMBER", "KMI-L", public=True)


def test_list_attribute_gets_a_wide_column_and_core_element_order():
    x = attribute_xml("Colors", "LOOKUP", "A-IU-", enumeration="CExampleColor", format="/list")
    assert "<DB_TABLE_COLUMN_DECLARE_TYPE>VARCHAR2(4000)</DB_TABLE_COLUMN_DECLARE_TYPE>" in x
    tags = _tags(x)
    assert tags.index("<ENUMERATION_NAME>") < tags.index("<FORMAT>")  # as in every Core /LIST attribute
    x = attribute_xml("Colors", "ENUMERATION", enumeration="CExampleColor", format="LIST",
                      properties={"DB_TABLE_COLUMN_DECLARE_TYPE": "VARCHAR2(200)"})
    assert "VARCHAR2(200)" in x and "VARCHAR2(4000)" not in x
    with pytest.raises(ScaffoldError, match="LIST"):
        attribute_xml("Note", "TEXT", length=10, format="LIST")
    with pytest.raises(ScaffoldError, match="UPPER_SNAKE"):
        attribute_xml("Note", "TEXT", length=10, properties={"labelText": "x"})


def test_parse_type_reads_the_text_syntax():
    assert parse_type("TEXT(5)/UPPERCASE") == {"datatype": "TEXT", "length": 5, "format": "UPPERCASE"}
    assert parse_type("lookup(CExampleColor)/LIST") == {"datatype": "LOOKUP", "enumeration": "CExampleColor", "format": "LIST"}
    assert parse_type("NUMBER(10)") == {"datatype": "NUMBER", "precision": 10}
    assert parse_type("DATE") == {"datatype": "DATE"}
    for bad in ("TEXT(x)", "DATE(3)", "TEXT(5", "TEXT 5"):
        with pytest.raises(ScaffoldError):
            parse_type(bad)


THING = [
    {"name": "ThingNo", "datatype": "NUMBER", "flags": "KMI-L"},
    {"name": "Description", "datatype": "TEXT(100)", "flags": "AMIUL"},
    {"name": "Contract", "datatype": "TEXT(5)/UPPERCASE", "flags": "AMI-L"},
    {"name": "ContractDesc", "datatype": "TEXT(100)", "flags": "A----", "derived": True},
]
SITE_REF = {"name": "ContractRef", "to_entity": "Site", "keys": ["Contract"], "use_columns": ["Description"],
            "use_aliases": ["ContractDesc"]}


def test_entity_xml_element_order():
    text, notes = entity_xml("CExampleThing", "example", THING, [SITE_REF], validity="ActiveBlocked",
                             properties={"LABEL_TEXT": "Thing"},
                             states=[{"name": "{start}", "transitions": [{"to_state": "Planned"}]},
                                     {"name": "Planned", "entry_actions": ["NotifyPlanner"],
                                      "transitions": [{"event": "Release", "condition": "IsComplete", "to_state": "Released"}]},
                                     {"name": "Released", "type": "final"}])
    top = [ln.strip() for ln in text.splitlines() if ln.startswith("   <") and not ln.startswith("    ")]
    assert top == ["<CODE_GENERATION_PROPERTIES>", "</CODE_GENERATION_PROPERTIES>", "<DIAGRAMS>", "</DIAGRAMS>",
                   "<NAME>CExampleThing</NAME>", "<COMPONENT>EXAMPLE</COMPONENT>", "<LAYER>Cust</LAYER>",
                   "<VALIDITY>ActiveBlocked</VALIDITY>", "<ATTRIBUTES>", "</ATTRIBUTES>", "<ASSOCIATIONS>",
                   "</ASSOCIATIONS>", "<STATES>", "</STATES>"]
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<ENTITY ') and text.endswith("</ENTITY>")
    assert "<NAME>{start}</NAME>\n         <STATE_TYPE>INITIAL_STATE</STATE_TYPE>" in text
    assert "<STATE_TYPE>FINAL_STATE</STATE_TYPE>" in text
    t = _tags(text[text.index("<EVENT>Release"):])
    assert t[:3] == ["<EVENT>", "<CONDITION>", "<TO_STATE>"]
    assert "<FORMAT>UPPERCASE</FORMAT>" in text and "<LENGTH>5</LENGTH>" in text
    assert text.count("<IS_PUBLIC>0</IS_PUBLIC>") == 1  # only the key
    assert not any("derived" in n for n in notes), notes  # ContractDesc comes from ContractRef
    lookup, _ = entity_xml("CExampleColor", "EXAMPLE", [{"name": "ColorCode", "datatype": "TEXT(10)", "flags": "KMI-L"}],
                           kind="lookup")
    assert "<DB_IMPLEMENTATION>lookup</DB_IMPLEMENTATION>" in lookup


def test_entity_xml_refuses_what_wont_generate():
    key = [THING[0]]
    for kwargs, msg in [
        ({"attributes": THING[1:]}, "key attribute"),
        ({"attributes": key + [{"name": "X", "datatype": "TEXT(5)", "flag": "A-IU-"}]}, "unknown flag"),
        ({"attributes": key + [{"name": "thingno", "datatype": "NUMBER"}]}, "more than once"),
        ({"attributes": key + [{"name": "X", "datatype": "TEXT"}]}, "attribute X: TEXT needs a length"),
        ({"attributes": key + [{"name": "X", "datatype": "TEXT(5)", "length": 6}]}, "doesn't match"),
        ({"attributes": key, "associations": [SITE_REF]}, "Contract isn't one of the attributes"),
        ({"attributes": key, "states": [{"name": "Planned"}]}, "exactly one initial state"),
        ({"attributes": key, "states": [{"name": "{start}", "transitions": [{"to_state": "Nowhere"}]}]}, "Nowhere"),
        ({"attributes": key, "validity": "Sometimes"}, "validity"),
        ({"attributes": key, "kind": "view"}, "kind"),
    ]:
        with pytest.raises(ScaffoldError, match=msg):
            entity_xml("CExampleThing", "EXAMPLE", **kwargs)
    with pytest.raises(ScaffoldError, match="PascalCase"):
        entity_xml("c_example", "EXAMPLE", key)
    company = {"name": "CompanyRef", "to_entity": "Company", "keys": ["Company in ContractRef"]}
    for assocs, msg in [
        ([company], "ContractRef isn't another of the associations"),
        ([dict(SITE_REF, keys=["Contract"]), company], "needs ContractRef to bring in Company"),
    ]:
        with pytest.raises(ScaffoldError, match=msg):
            entity_xml("CExampleThing", "EXAMPLE", THING, assocs)
    _, notes = entity_xml("CExampleThing", "EXAMPLE", key + [{"name": "Orphan", "datatype": "TEXT(5)", "flags": "A----",
                                                              "derived": True}])
    assert any("Orphan is derived" in n for n in notes), notes


CUST_FILE = """<?xml version="1.0" encoding="UTF-8"?>
<ENTITY xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns="urn:ifsworld-com:schemas:entity_entity">
   <COMMENTS>
      <COMMENT>
         <POSITION>0</POSITION>
         <COMMENT_TEXT>/*
Date    Sign    History
------  ------  ---------------------------------------------------------
240101  JoDoe   Added CNote.
*/
</COMMENT_TEXT>
         <SECTION>top</SECTION>
      </COMMENT>
   </COMMENTS>
   <NAME>CustomerOrder</NAME>
   <COMPONENT>ORDER</COMPONENT>
   <LAYER>Cust</LAYER>
   <ATTRIBUTES>
      <ATTRIBUTE>
         <NAME>CNote</NAME>
         <DATATYPE>TEXT</DATATYPE>
         <LENGTH>100</LENGTH>
      </ATTRIBUTE>
   </ATTRIBUTES>
   <STATES>
   </STATES>
</ENTITY>
""".replace("\n", "\r\n")
CORE_FILE = """<?xml version="1.0" encoding="UTF-8"?>
<ENTITY xmlns="urn:ifsworld-com:schemas:entity_entity"><NAME>CustomerOrder</NAME><COMPONENT>ORDER</COMPONENT>
<ATTRIBUTES><ATTRIBUTE><NAME>OrderNo</NAME></ATTRIBUTE><ATTRIBUTE><NAME>SalesmanCode</NAME></ATTRIBUTE></ATTRIBUTES>
<ASSOCIATIONS><ASSOCIATION><NAME>SalesmanRef</NAME></ASSOCIATION></ASSOCIATIONS></ENTITY>"""
SALESMAN = [{"name": "CSalesmanName", "datatype": "TEXT(100)", "flags": "A----", "derived": True}]
SALESMAN_REF = [{"name": "CSalesmanRef", "to_entity": "PersonInfo", "keys": ["SalesmanCode"], "target_keys": ["PersonId"],
                 "use_columns": ["Name"], "use_aliases": ["CSalesmanName"]}]


def test_entity_additions_keep_order_line_endings_and_history():
    text, notes = entity_additions(CUST_FILE, SALESMAN, SALESMAN_REF, sign="JoDoe", core=CORE_FILE)
    assert "\n" not in text.replace("\r\n", "")  # still CRLF only
    lines = text.split("\r\n")
    top = [ln.strip() for ln in lines if ln.startswith("   <") and not ln.startswith("    ")]
    assert top == ["<COMMENTS>", "</COMMENTS>", "<NAME>CustomerOrder</NAME>", "<COMPONENT>ORDER</COMPONENT>",
                   "<LAYER>Cust</LAYER>", "<ATTRIBUTES>", "</ATTRIBUTES>", "<ASSOCIATIONS>", "</ASSOCIATIONS>",
                   "<STATES>", "</STATES>"]
    assert text.index("<NAME>CNote</NAME>") < text.index("<NAME>CSalesmanName</NAME>")
    rule = lines.index("------  ------  ---------------------------------------------------------")
    assert lines[rule + 1].endswith("  JoDoe   Added CSalesmanName and CSalesmanRef.")  # newest first
    assert lines[rule + 2] == "240101  JoDoe   Added CNote."
    assert not any("derived" in n or "brings in" in n for n in notes), notes

    # A file with nothing but its head gets new blocks in the skill's order.
    bare = '<?xml version="1.0" encoding="UTF-8"?>\n<ENTITY xmlns="urn:ifsworld-com:schemas:entity_entity">\n' \
           "   <NAME>CustomerOrder</NAME>\n   <COMPONENT>ORDER</COMPONENT>\n   <LAYER>Cust</LAYER>\n</ENTITY>"
    text, notes = entity_additions(bare, SALESMAN, SALESMAN_REF, history="Salesperson name.", core=CORE_FILE)
    assert "\r" not in text
    top = [ln.strip() for ln in text.splitlines() if ln.startswith("   <") and not ln.startswith("    ")]
    assert top == ["<COMMENTS>", "</COMMENTS>", "<NAME>CustomerOrder</NAME>", "<COMPONENT>ORDER</COMPONENT>",
                   "<LAYER>Cust</LAYER>", "<ATTRIBUTES>", "</ATTRIBUTES>", "<ASSOCIATIONS>", "</ASSOCIATIONS>"]
    assert "  SIGN    Salesperson name.\n*/\n</COMMENT_TEXT>\n         <SECTION>top</SECTION>" in text
    assert "in a new COMMENTS block" in notes[0]


def test_entity_additions_refuse_what_is_already_there():
    for attrs, assocs, msg in [
        ([{"name": "cnote", "datatype": "TEXT(10)"}], None, "CNote is already in the file|cnote is already in the file"),
        ([{"name": "OrderNo", "datatype": "TEXT(10)"}], None, "is Core's"),
        (None, [{"name": "SalesmanRef", "to_entity": "PersonInfo", "keys": ["SalesmanCode"]}], "is Core's"),
        (None, [{"name": "CRef", "to_entity": "PersonInfo", "keys": ["Nowhere"]}], "Nowhere isn't one of the attributes"),
        (None, None, "nothing to add"),
    ]:
        with pytest.raises(ScaffoldError, match=msg):
            entity_additions(CUST_FILE, attrs, assocs, core=CORE_FILE)
    # Keys may be Core attributes, Cust attributes already in the file, or come in through a reference the entity has.
    text, _ = entity_additions(CUST_FILE, None, [{"name": "CRef", "to_entity": "PersonInfo",
                                                  "keys": ["CNote", "SalesmanCode", "Name in SalesmanRef"]}], core=CORE_FILE)
    assert "<REFERENCE_ALIAS>SalesmanRef</REFERENCE_ALIAS>" in text
    with pytest.raises(ScaffoldError, match="well-formed"):
        entity_additions("<ENTITY>", SALESMAN, None)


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


def test_find_methods_ignores_trailing_comments():
    src = """PROCEDURE Commented___ (
   a_    IN     VARCHAR2, -- the first value (see b_;
   attr_ IN OUT VARCHAR2 ); -- note;

PROCEDURE Commented___ (
   a_    IN     VARCHAR2, -- the first value (see b_;
   attr_ IN OUT VARCHAR2 ) -- note;
IS
BEGIN
   NULL;
END Commented___;

FUNCTION Get___ RETURN VARCHAR2 IS -- note; here
BEGIN
   RETURN '--;';
END Get___;
"""
    spec, impl = find_methods(src, "Commented___", specs=True)
    assert not spec.body and spec.signature.endswith("\n   attr_ IN OUT VARCHAR2 )") and spec.params == ["a_", "attr_"]
    assert impl.body and impl.signature.endswith("attr_ IN OUT VARCHAR2 ) -- note;") and impl.params == ["a_", "attr_"]
    [get] = find_methods(src, "Get___")
    assert get.body and get.signature == "FUNCTION Get___ RETURN VARCHAR2" and get.params == []


def test_find_methods_matches_return_in_any_case():
    src = """function Cached___ return NUMBER RESULT_CACHE RELIES_ON (example_tab)
IS
BEGIN
   RETURN 1;
END Cached___;

FUNCTION Get_Return_Value___ (
   a_ IN VARCHAR2 DEFAULT 'return',
   b_ IN NUMBER ) return NUMBER
IS
BEGIN
   RETURN 1;
END Get_Return_Value___;
"""
    [cached] = find_methods(src, "Cached___")
    assert cached.is_function and cached.params == []  # the RELIES_ON list isn't a parameter list
    [get] = find_methods(src, "Get_Return_Value___")
    assert get.params == ["a_", "b_"]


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


async def test_cust_only_unit_component_comes_from_the_workspace(tmp_path):
    ws = tmp_path / "workspace"
    sc = Scaffold(dataclasses.replace(S, core=str(tmp_path / "no-core"), cust=str(ws), sign="JoDoe"))
    with pytest.raises(ScaffoldError, match="give component"):
        await sc.file("plsql", "CExampleThing")
    model = ws / "appsrv" / "model" / "appsrv" / "CExampleThing-Cust.entity"
    model.parent.mkdir(parents=True)
    model.write_text("<ENTITY/>")
    r = await sc.file("plsql", "CExampleThing")
    assert r["path"] == ws / "appsrv" / "source" / "appsrv" / "database" / "CExampleThing-Cust.plsql"
    assert "--  Component:    APPSRV" in r["text"] and r["companion"] is None
    util = ws / "order" / "model" / "order" / "CExampleUtil-Cust.utility"
    util.parent.mkdir(parents=True)
    util.write_text("<UTILITY/>")
    assert (await sc.file("plsql", "CExampleUtil"))["path"].parents[1].name == "order"
    # In two components: ambiguous
    other = ws / "order" / "model" / "order" / "CExampleThing-Cust.entity"
    other.write_text("<ENTITY/>")
    with pytest.raises(ScaffoldError, match="APPSRV, ORDER: give component"):
        await sc.file("plsql", "CExampleThing")
    assert (await sc.file("plsql", "CExampleThing", component="ORDER"))["path"].parents[1].name == "order"


async def test_value_list_is_a_lookup_when_the_user_prefers_lookups(tmp_path):
    ws, core = tmp_path / "workspace", tmp_path / "core"
    for f in ("order/model/order/CustomerOrder.entity", "order/model/order/CustomerOrderStatus.enumeration"):
        (core / f).parent.mkdir(parents=True, exist_ok=True)
        (core / f).write_text("<X/>")
    base = dataclasses.replace(S, core=str(core), cust=str(ws), preferences={})
    sc = Scaffold(dataclasses.replace(base, preferences={"value_lists": "lookups"}))
    r = await sc.file("enumeration", "CExampleColor", component="APPSRV")
    assert r["path"] == ws / "appsrv" / "model" / "appsrv" / "CExampleColor-Cust.entity"
    text, notes = r["text"], "\n".join(r["notes"])
    for prop in ("<DB_IMPLEMENTATION>lookup</DB_IMPLEMENTATION>", "<DB_OBJVERSION_STYLE>number</DB_OBJVERSION_STYLE>",
                 "<DB_SORT_COLUMN>SEQ_NO</DB_SORT_COLUMN>", "<VALIDITY>ActiveHiddenBlocked</VALIDITY>"):
        assert prop in text, prop
    names = re.findall(r"<ATTRIBUTE>\s*<NAME>(\w+)</NAME>", text)
    assert names == ["ExampleColor", "ClientValue", "SeqNo"], names
    assert "<IS_PRIMARY_KEY>1</IS_PRIMARY_KEY>" in text[:text.index("ClientValue")]
    assert "value_lists" in notes and "force_enumeration=True" in notes
    assert "INSERT INTO C_EXAMPLE_COLOR_TAB (EXAMPLE_COLOR, CLIENT_VALUE, ROWVERSION, SEQ_NO, ROWSTATE)" in notes
    # An enumeration when asked explicitly, when extending Core's, or when the workspace has one
    r = await sc.file("enumeration", "CExampleColor", component="APPSRV", force_enumeration=True)
    assert r["path"].name == "CExampleColor-Cust.enumeration" and "<VALUES>" in r["text"]
    assert (await sc.file("enumeration", "CustomerOrderStatus"))["path"].suffix == ".enumeration"
    sc.write(r["path"], r["text"])
    assert (await sc.file("enumeration", "CExampleColor"))["path"].suffix == ".enumeration"
    # Without the preference an enumeration stays one; kind=lookup always writes a lookup
    plain = Scaffold(base)
    assert (await plain.file("enumeration", "CExampleSize", component="APPSRV"))["path"].suffix == ".enumeration"
    r = await plain.file("lookup", "CExampleSize", component="APPSRV")
    assert r["path"].suffix == ".entity" and "<DB_SORT_COLUMN>SEQ_NO</DB_SORT_COLUMN>" in r["text"]
    assert not any("value_lists = " in n for n in r["notes"])
    with pytest.raises(ScaffoldError, match="Core entity"):
        await plain.file("lookup", "CustomerOrder")


async def test_both_lookup_tools_write_the_same_skeleton_and_seed_note(tmp_path):
    sc = Scaffold(dataclasses.replace(S, cust=str(tmp_path / "workspace"), core=""))
    skeleton = await sc.file("lookup", "CExampleColor", component="APPSRV")
    attrs = [{"name": "ExampleColor", "datatype": "TEXT(10)", "flags": "KMI-L"},
             {"name": "ClientValue", "datatype": "TEXT(35)", "flags": "A-IU-"},
             {"name": "SeqNo", "datatype": "NUMBER", "flags": "A-IU-"}]
    r = sc.new_entity("CExampleColor", "APPSRV", attrs, kind="lookup")
    assert r["text"] == skeleton["text"]
    seed = next(n for n in r["notes"] if ".ins" in n)
    assert "INSERT INTO C_EXAMPLE_COLOR_TAB (EXAMPLE_COLOR, CLIENT_VALUE, SEQ_NO, ROWVERSION, ROWSTATE)" in seed
    # Without SeqNo there is no sort column, and a note says so; a given validity is kept.
    r = sc.new_entity("CExampleSize", "APPSRV", attrs[:2], kind="lookup", validity="DateInterval")
    assert "<DB_OBJVERSION_STYLE>number</DB_OBJVERSION_STYLE>" in r["text"] and "DB_SORT_COLUMN" not in r["text"]
    assert "<VALIDITY>DateInterval</VALIDITY>" in r["text"] and any("SeqNo" in n for n in r["notes"])
    assert "(EXAMPLE_COLOR, CLIENT_VALUE, ROWVERSION, ROWVALIDFROM, ROWVALIDTO) SELECT" in next(
        n for n in r["notes"] if ".ins" in n)
    assert not any(".ins" in n for n in sc.new_entity("CExampleThing", "APPSRV", attrs)["notes"])


async def test_history_line_uses_the_configured_sign(tmp_path):
    ws = tmp_path / "workspace"
    base = dataclasses.replace(S, cust=str(ws), core="")
    r = await Scaffold(dataclasses.replace(base, sign="JoDoe")).file("views", "CExampleThing", component="APPSRV")
    assert any(ln.endswith("  JoDoe   <describe the change>") for ln in r["text"].splitlines()), r["text"]
    assert not any("Replace SIGN" in n for n in r["notes"])
    r = await Scaffold(dataclasses.replace(base, sign="")).file("views", "CExampleThing", component="APPSRV")
    assert any(ln.endswith("  SIGN    <describe the change>") for ln in r["text"].splitlines()), r["text"]
    assert any("Replace SIGN" in n for n in r["notes"])


def test_cdb_entities_are_ordered_parents_first(tmp_path):
    line, tag = tmp_path / "CExampleLine-Cust.entity", tmp_path / "CExampleTag-Cust.entity"
    line.write_text('<ENTITY xmlns="urn:ifsworld-com:schemas:entity_entity"><NAME>CExampleLine</NAME></ENTITY>')
    tag.write_text('<ENTITY xmlns="urn:ifsworld-com:schemas:entity_entity"><ASSOCIATIONS>\n'
                   + reference_xml("LineRef", "CExampleLine", ["LineNo"], parent=True) + "\n"
                   + reference_xml("SiteRef", "Site", ["Contract"]) + "\n</ASSOCIATIONS></ENTITY>")
    assert _references([tag]) == {"cexampleline", "site"}
    units = [{"name": "CExampleTag", "refs": _references([tag])}, {"name": "CExampleLine", "refs": _references([line])}]
    ordered, cycle = _parents_first(units)
    assert [u["name"] for u in ordered] == ["CExampleLine", "CExampleTag"] and cycle == []
    units[1]["refs"] = {"cexampletag"}
    ordered, cycle = _parents_first(units)
    assert [u["name"] for u in ordered] == ["CExampleTag", "CExampleLine"] and cycle == ["CExampleTag", "CExampleLine"]


async def test_cdb_needs_a_description_for_several_entities(tmp_path):
    sc = Scaffold(dataclasses.replace(S, cust=str(tmp_path), core=""))
    with pytest.raises(ScaffoldError, match="description"):
        await sc.cdb(["CExampleLine", "CExampleTag"])


def _cre_table(table, cols):
    sets = "\n".join(f"   Database_SYS.Set_Table_Column(columns_, '{c}', '{t}', 'Y');" for c, t in cols)
    return (f"-------------------- TABLE DEFINITIONS {'-' * 38}\n\nDECLARE\n   table_name_ VARCHAR2(30) := '{table}';\n"
            f"   columns_    Database_SYS.ColumnTabType;\nBEGIN\n   Database_SYS.Reset_Column_Table(columns_);\n{sets}\n"
            "   Database_SYS.Create_Or_Replace_Table(table_name_, columns_, '&IFSAPP_DATA', NULL, TRUE);\nEND;\n/\n")


async def test_cdb_per_entity_preference_writes_a_new_cdb_per_entity_change(tmp_path):
    ws = tmp_path / "workspace"
    model = ws / "appsrv" / "model" / "appsrv" / "CExampleThing-Cust.entity"
    model.parent.mkdir(parents=True)
    model.write_text('<ENTITY xmlns="urn:ifsworld-com:schemas:entity_entity"><NAME>CExampleThing</NAME></ENTITY>')
    cre = tmp_path / "build" / "gen" / "db" / "appsrv" / "database" / "appsrv" / "CExampleThing.cre"
    cre.parent.mkdir(parents=True)
    cols = [("THING_NO", "NUMBER"), ("ROWVERSION", "NUMBER"), ("C_NOTE", "VARCHAR2(200)")]
    cre.write_text(_cre_table("C_EXAMPLE_THING_TAB", cols), "utf-8")
    os.utime(cre, (model.stat().st_mtime + 10,) * 2)
    folder = ws / "appsrv" / "source" / "appsrv" / "database"
    folder.mkdir(parents=True)
    feature = folder / "010126_ExampleFeature_Appsrv.cdb"
    feature.write_text(cdb.render(cdb.parse(_cre_table("C_EXAMPLE_THING_TAB", cols[:2])), feature.name, "APPSRV",
                                  "added C_EXAMPLE_THING_TAB"), "utf-8")
    base = dataclasses.replace(S, cust=str(ws), core="", gen_mode="in-place")

    # By default the new column extends the feature's .cdb, found by description or by its table.
    for desc in ("Example feature", None):
        r = await Scaffold(base).cdb("CExampleThing", desc)
        assert r["update"] and r["path"] == feature, r["notes"]

    # per_entity: a new file named for the change, with only the new column.
    sc = Scaffold(dataclasses.replace(base, preferences={"cdb": "per_entity"}))
    r = await sc.cdb("CExampleThing", "Example feature")
    assert not r["update"] and r["path"] == folder / cdb.file_name("Example feature", "APPSRV"), r["notes"]
    r = await sc.cdb("CExampleThing", "Add note")
    assert not r["update"] and r["path"].name.endswith("_AddNote_Appsrv.cdb")
    assert [list(b.columns) for b in cdb.parse(r["text"])] == [["C_NOTE"]]
    assert not r["path"].exists() and feature.read_text("utf-8").count("C_NOTE") == 0
    r_default = await sc.cdb("CExampleThing")
    assert r_default["path"].name.endswith("_CExampleThing_Appsrv.cdb") and not r_default["update"]
    with pytest.raises(ScaffoldError, match="once per entity"):
        await sc.cdb(["CExampleThing", "CExampleOther"], "Example feature")

    # The same change's file (today, same name) grows; nothing to add once it has everything.
    sc.write(r["path"], r["text"])
    cre.write_text(_cre_table("C_EXAMPLE_THING_TAB", cols + [("C_EXTRA", "NUMBER")]), "utf-8")
    os.utime(cre, (model.stat().st_mtime + 20,) * 2)
    again = await sc.cdb("CExampleThing", "Add note")
    assert again["update"] and again["path"] == r["path"] and "C_EXTRA" in again["diff"], again["notes"]
    assert not [ln for ln in again["diff"].splitlines() if ln.startswith("+") and "C_NOTE" in ln]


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
async def test_feature_cdb_for_several_entities_then_extended(env):
    sc, g = env
    line = await sc.file("entity", "CExampleLine", component="APPSRV")
    sc.write(line["path"], _insert(line["text"], "</ENTITY>", "\n".join([
        "   <ATTRIBUTES>", attribute_xml("LineNo", "NUMBER", "KMI-L"),
        attribute_xml("Description", "TEXT", "AMIUL", length=100), "   </ATTRIBUTES>"])))
    tag = await sc.file("entity", "CExampleTag", component="APPSRV")
    sc.write(tag["path"], _insert(tag["text"], "</ENTITY>", "\n".join([
        "   <ATTRIBUTES>", attribute_xml("LineNo", "NUMBER", "PMI--"), attribute_xml("TagNo", "NUMBER", "KMI-L"),
        "   </ATTRIBUTES>", "   <ASSOCIATIONS>", reference_xml("LineRef", "CExampleLine", ["LineNo"], parent=True),
        "   </ASSOCIATIONS>"])))
    await _generate_clean(g, line["path"])
    await _generate_clean(g, tag["path"])

    # One file for the feature, the parent's table and keys before the child's.
    c = await sc.cdb(["CExampleTag", "CExampleLine"], "Example feature")
    assert c["path"].name.endswith("_ExampleFeature_Appsrv.cdb") and not c["update"]
    names = [b.name for b in cdb.parse(c["text"])]
    assert names.index("C_EXAMPLE_LINE_TAB") < names.index("C_EXAMPLE_LINE_PK") < names.index("C_EXAMPLE_TAG_TAB")
    assert sum(ln.startswith("--  ") and "added C_EXAMPLE_" in ln for ln in c["text"].splitlines()) == 2
    sc.write(c["path"], c["text"])

    # A new column on the parent goes into the feature's .cdb, in the table's own block.
    text = line["path"].read_text("utf-8").replace(
        "   </ATTRIBUTES>", attribute_xml("CNote", "TEXT", "A-IU-", length=200) + "\n   </ATTRIBUTES>")
    line["path"].write_text(text, "utf-8")
    await _generate_clean(g, line["path"])
    u = await sc.cdb("CExampleLine")
    assert u["update"] and u["path"] == c["path"], u["notes"]
    assert "+   Database_SYS.Set_Table_Column(columns_, 'C_NOTE', 'VARCHAR2(200)', 'Y');" in u["diff"]
    sc.extend(u["path"], u["text"])
    blocks = cdb.parse(u["path"].read_text("utf-8"))
    assert "C_NOTE" in next(b for b in blocks if b.table == "C_EXAMPLE_LINE_TAB" and b.is_table).columns
    assert b"\r\n" in u["path"].read_bytes()
    again = await sc.cdb(["CExampleLine", "CExampleTag"], "Example feature")
    assert again["text"] is None, again["notes"]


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
async def test_fragment_and_its_plsvc_generate_through_a_projection(env):
    """A new Cust fragment with a function, its .plsvc (no projection offered) and a new Cust
    projection that includes it: the projection generates with the fragment's implementation."""
    sc, g = env
    r = await sc.file("fragment", "CExampleThingDialog", component="APPSRV")
    assert r["path"].name == "CExampleThingDialog-Cust.fragment" and r["path"].parent.name == "appsrv"
    assert "include fragment CExampleThingDialog;" in r["notes"][0]
    sc.write(r["path"], r["text"].rstrip() + "\n\nfunction GetExampleText Text;\n")
    p = await sc.file("plsvc", "CExampleThingDialog", component="APPSRV")
    assert p["companion"] is None and "--  Fragment:     CExampleThingDialog" in p["text"], p["notes"]
    sc.write(p["path"], p["text"] + "FUNCTION Get_Example_Text___ RETURN VARCHAR2\nIS\nBEGIN\n   RETURN NULL;\nEND Get_Example_Text___;\n")
    j = await sc.file("projection", "CExampleThingHandling", component="APPSRV")
    text, n = re.subn(r"(-+ FRAGMENTS -+\n)", r"\1include fragment CExampleThingDialog;\n", j["text"], count=1)
    assert n == 1
    sc.write(j["path"], text)
    await _generate_clean(g, j["path"])
    gen = sc.s.gen_root / "db" / "appsrv" / "database" / "appsrv"
    assert "Get_Example_Text___" in (gen / "CExampleThingHandling-Base.plsvc").read_text("utf-8", errors="replace")


async def test_fragment_kind_and_the_model_a_plsvc_belongs_to(tmp_path):
    ws, core = tmp_path / "workspace", tmp_path / "core"
    frag = core / "order" / "model" / "order" / "CustomerOrderDialog.fragment"
    frag.parent.mkdir(parents=True)
    frag.write_text('fragment CustomerOrderDialog;\ncomponent ORDER;\nlayer Core;\ndescription "An order dialog";\n')
    sc = Scaffold(dataclasses.replace(S, core=str(core), cust=str(ws)))
    r = await sc.file("fragment", "CustomerOrderDialog")
    assert r["extends"] == frag and r["path"] == ws / "order" / "model" / "order" / "CustomerOrderDialog-Cust.fragment"
    assert r["text"].startswith('fragment CustomerOrderDialog;\ncomponent ORDER;\nlayer Cust;\ndescription "An order dialog";\n')
    assert [ln for ln in r["text"].splitlines() if ln.startswith("---")] == [
        "--------------------------------- FRAGMENTS ---------------------------------",
        "----------------------------- CLIENT FRAGMENTS ------------------------------",
        "--------------------------- PROJECTION FRAGMENTS ----------------------------"]
    # A Core fragment's .plsvc needs a -Cust.fragment, not a -Cust.projection
    p = await sc.file("plsvc", "CustomerOrderDialog")
    assert p["companion"][0].name == "CustomerOrderDialog-Cust.fragment" and "--  Fragment:" in p["text"]
    # A new Cust unit's .plsvc: its fragment in the workspace, or a projection when there's none
    with pytest.raises(ScaffoldError, match="no Core projection/fragment named CExampleDialog"):
        await sc.file("plsvc", "CExampleDialog")
    (ws / "appsrv" / "model" / "appsrv").mkdir(parents=True)
    (ws / "appsrv" / "model" / "appsrv" / "CExampleDialog-Cust.fragment").write_text("fragment CExampleDialog;\n")
    p = await sc.file("plsvc", "CExampleDialog")
    assert p["companion"] is None and p["path"].parents[1].name == "appsrv" and "--  Fragment:" in p["text"]
    p = await sc.file("plsvc", "CExampleHandling", component="APPSRV")
    assert p["companion"][0].name == "CExampleHandling-Cust.projection" and "--  Logical unit:" in p["text"]


@live
async def test_scaffold_entity_generates_lookup_list_reference_and_states(env, tmp_path):
    sc, g = env
    r = sc.new_entity("CExampleColor", "APPSRV", kind="lookup", validity="ActiveHiddenBlocked", attributes=[
        {"name": "ColorCode", "datatype": "TEXT(10)/UPPERCASE", "flags": "KMI-L"},
        {"name": "Description", "datatype": "TEXT(100)", "flags": "AMIUL"},
    ])
    sc.write(r["path"], r["text"])
    await _generate_clean(g, r["path"])

    states = [{"name": "{start}", "transitions": [{"to_state": "Planned"}]},
              {"name": "Planned", "entry_actions": ["NotifyPlanner"],
               "transitions": [{"event": "Release", "condition": "IsComplete", "to_state": "Released"},
                               {"event": "Cancel", "to_state": "Cancelled"}]},
              {"name": "Released", "transitions": [{"event": "Cancel", "to_state": "Cancelled"}]},
              {"name": "Cancelled", "type": "FINAL"}]
    attrs = THING + [{"name": "Colors", "datatype": "LOOKUP(CExampleColor)/LIST"}]
    r = sc.new_entity("CExampleThing", "APPSRV", attrs, [SITE_REF], states)
    assert r["path"] == tmp_path / "workspace" / "appsrv" / "model" / "appsrv" / "CExampleThing-Cust.entity"
    sc.write(r["path"], r["text"])
    assert b"\r\n" in r["path"].read_bytes() and b"\n" not in r["path"].read_bytes().replace(b"\r\n", b"")
    await _generate_clean(g, r["path"])

    gen = sc.s.gen_root / "db" / "appsrv" / "database" / "appsrv"
    storage = (gen / "CExampleThing-Base.storage").read_text("utf-8")
    assert re.search(r"colors\s+VARCHAR2\(4000\)", storage), storage
    api = (gen / "CExampleThing.api").read_text("utf-8")
    rec = api[api.index("TYPE Public_Rec IS RECORD"):]
    rec = rec[:rec.index(");")]
    assert rec.lower().count("thing_no ") == 1, rec  # the key isn't added twice
    base = (gen / "CExampleThing-Base.plsql").read_text("utf-8")
    assert "Finite_State_Machine___" in base and "Site_API.Exist" in base

    # The state machine's action and condition are declared without a body: the plsql
    # scaffold implements them unasked.
    p = await sc.file("plsql", "CExampleThing", component="APPSRV")
    assert "\nPROCEDURE Notify_Planner___ (" in p["text"] and "\nFUNCTION Is_Complete___ (" in p["text"], p["notes"]
    assert "@Override" not in p["text"]
    sc.write(p["path"], p["text"])
    await _generate_clean(g, p["path"])

    # The stub copies the base declaration (rec_ IN OUT). The generator writes the .apy's
    # forward declaration from the implementation, so Core's IN variant (CcCase.Enter_Open___
    # takes rec_ IN) generates cleanly too, with a matching declaration.
    def rec_modes() -> list[str]:
        apy = (gen / "CExampleThing.apy").read_text("utf-8")
        return re.findall(r"PROCEDURE Notify_Planner___ \(\s*rec_\s+(IN OUT|IN)\s", apy)

    assert rec_modes() == ["IN OUT", "IN OUT"]
    raw = p["path"].read_bytes()
    variant = raw.replace(b"Notify_Planner___ (\r\n   rec_  IN OUT", b"Notify_Planner___ (\r\n   rec_  IN    ")
    assert variant != raw
    p["path"].write_bytes(variant)
    await _generate_clean(g, p["path"])
    assert rec_modes() == ["IN", "IN"]

    # It never replaces a file, and it won't redo a Core entity.
    again = sc.new_entity("CExampleThing", "APPSRV", attrs)
    assert again["exists"] and "already exists" in again["notes"][0]
    with pytest.raises(ScaffoldError, match="already exists"):
        sc.write(again["path"], again["text"])
    with pytest.raises(ScaffoldError, match="Core entity"):
        sc.new_entity("CustomerOrder", "ORDER", attrs)
    c = await sc.cdb("CExampleThing")
    assert "'COLORS', 'VARCHAR2(4000)'" in c["text"], c["text"]



@live
async def test_scaffold_entity_generates_reference_options(env):
    """Custom delete behaviour, a key brought in by another reference (REFERENCE_ALIAS), a
    viewreference and a use label all generate."""
    sc, g = env
    attrs = THING + [{"name": "CompanyName", "datatype": "TEXT(100)", "flags": "A----", "derived": True}]
    assocs = [
        dict(SITE_REF, use_columns=["Description", "Company"], use_aliases=["ContractDesc", ""],
             use_labels=["Site Description", ""], delete_behaviour="CUSTOMLIST",
             delete_custom=["Check_Site_Delete__", ""]),
        {"name": "CompanyRef", "to_entity": "Company", "keys": ["Company in ContractRef"], "view_reference": True,
         "use_columns": ["Name"], "use_aliases": ["CompanyName"]},
    ]
    r = sc.new_entity("CExampleThing", "APPSRV", attrs, assocs)
    assert not any("brings in" in n or "derived" in n for n in r["notes"]), r["notes"]
    sc.write(r["path"], r["text"])
    await _generate_clean(g, r["path"])
    gen = sc.s.gen_root / "db" / "appsrv" / "database" / "appsrv"
    views = (gen / "CExampleThing-Base.views").read_text("utf-8")
    assert "Site/CUSTOMLIST=(Check_Site_Delete__,)" in views, views  # DELETE_BEHAVIOUR_CUSTOM
    assert "Prompt     = 'Site Description'" in views, views  # NAME_OF_LABEL
    base = (gen / "CExampleThing-Base.plsql").read_text("utf-8")
    assert "Company_API.Get_Name(Site_API.Get_Company(contract))" in base  # Company in ContractRef
    assert "Site_API.Exist" in base and "Company_API.Exist" not in base  # a viewreference isn't checked
    assert any("Check_Site_Delete__" in n for n in r["notes"]), r["notes"]

    # The base doesn't declare the custom delete check; the plsql scaffold stubs it (CUSTOMLIST:
    # one VARCHAR2 per key) and the stub generates.
    assert "Check_Site_Delete__" not in base
    p = await sc.file("plsql", "CExampleThing", component="APPSRV")
    assert "\nPROCEDURE Check_Site_Delete__ (\n   contract_ IN VARCHAR2 )\nIS" in p["text"], p["notes"]
    sc.write(p["path"], p["text"])
    await _generate_clean(g, p["path"])
    again = await sc.file("plsql", "CExampleThing", component="APPSRV")
    assert "Check_Site_Delete__" not in again["text"]  # the file has it now


@live
async def test_core_entity_custom_delete_methods_are_stubbed(env):
    """A CUSTOM reference added to a Core entity: its -Cust.plsql gets key_list_ stubs for the
    check and delete methods, and they generate."""
    sc, g = env
    r = sc.add_to_entity("CustomerOrder", SALESMAN, [dict(SALESMAN_REF[0], delete_behaviour="CUSTOM",
                                                          delete_custom=["Check_C_Salesman_Delete__", "C_Salesman_Delete__"])])
    sc.write(r["path"], r["text"])
    p = await sc.file("plsql", "CustomerOrder")
    for meth in ("Check_C_Salesman_Delete__", "C_Salesman_Delete__"):
        assert f"\nPROCEDURE {meth} (\n   key_list_ IN VARCHAR2 )\nIS" in p["text"], p["notes"]
    assert p["text"].index("LU SPECIFIC PRIVATE METHODS") < p["text"].index("Check_C_Salesman_Delete__")
    sc.write(p["path"], p["text"])
    await _generate_clean(g, p["path"])


@live
async def test_lookup_skeleton_generates_and_matches_the_seed_note(env):
    sc, g = env
    sc = Scaffold(dataclasses.replace(sc.s, preferences={"value_lists": "lookups"}))
    r = await sc.file("enumeration", "CExampleColor", component="APPSRV")
    sc.write(r["path"], r["text"])
    await _generate_clean(g, r["path"])
    cre = (sc.s.gen_root / "db" / "appsrv" / "database" / "appsrv" / "CExampleColor.cre").read_text("utf-8")
    # The .ins note's table, columns and number ROWVERSION are the generated table's
    assert "table_name_ VARCHAR2(30) := 'C_EXAMPLE_COLOR_TAB';" in cre, cre
    for col, typ in (("EXAMPLE_COLOR", "VARCHAR2(10)"), ("CLIENT_VALUE", "VARCHAR2(35)"), ("SEQ_NO", "NUMBER"),
                     ("ROWVERSION", "NUMBER"), ("ROWSTATE", "VARCHAR2(20)")):
        assert f"Set_Table_Column(columns_, '{col}', '{typ}'" in cre, col


@live
async def test_scaffold_entity_additions_generate(env):
    """A batch added to a Core entity without a -Cust.entity, then a second batch on top."""
    sc, g = env
    r = sc.add_to_entity("CustomerOrder", [{"name": "CDeliveryNote", "datatype": "TEXT(2000)"}] + SALESMAN,
                         [dict(SALESMAN_REF[0], delete_behaviour="NOCHECK")])
    assert not r["exists"] and r["path"].name == "CustomerOrder-Cust.entity"
    sc.write(r["path"], r["text"])
    await _generate_clean(g, r["path"])
    r = sc.add_to_entity("CustomerOrder", [{"name": "CPriority", "datatype": "NUMBER", "flags": "A-IUL"}], history="Priority.")
    assert r["exists"]
    sc.extend(r["path"], r["text"])
    raw = r["path"].read_bytes()
    assert b"\n" not in raw.replace(b"\r\n", b"")
    lines = raw.decode("utf-8").split("\r\n")
    rule = next(i for i, ln in enumerate(lines) if ln.startswith("------  ------  "))
    assert lines[rule + 1].endswith("Priority.") and lines[rule + 2].endswith("Added CDeliveryNote, CSalesmanName and CSalesmanRef.")
    await _generate_clean(g, r["path"])
    api = (sc.s.gen_root / "db" / "order" / "database" / "order" / "CustomerOrder.api").read_text("utf-8", errors="replace")
    assert "Get_C_Priority" in api and "Get_C_Delivery_Note" in api
    with pytest.raises(ScaffoldError, match="already in the file"):
        sc.add_to_entity("CustomerOrder", [{"name": "CPriority", "datatype": "NUMBER"}])
    with pytest.raises(ScaffoldError, match="scaffold_entity"):
        sc.add_to_entity("CExampleNothing", [{"name": "CPriority", "datatype": "NUMBER"}])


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


@live
async def test_dateinterval_lookup_table_has_rowvalidfrom_and_rowvalidto(env, tmp_path):
    sc, g = env
    r = sc.new_entity("CExampleSize", "APPSRV", kind="lookup", validity="DateInterval", attributes=[
        {"name": "SizeCode", "datatype": "TEXT(10)/UPPERCASE", "flags": "KMI-L"},
        {"name": "Description", "datatype": "TEXT(100)", "flags": "AMIUL"},
    ])
    sc.write(r["path"], r["text"])
    await _generate_clean(g, r["path"])
    cre = next(tmp_path.rglob("CExampleSize.cre")).read_text("utf-8")
    assert "'ROWVALIDFROM', 'DATE', 'Y'" in cre and "'ROWVALIDTO', 'DATE', 'Y'" in cre and "'ROWSTATE'" not in cre
    seed = next(n for n in r["notes"] if ".ins" in n)
    assert "ROWVERSION, ROWVALIDFROM, ROWVALIDTO) SELECT" in seed and "ROWSTATE" not in seed
