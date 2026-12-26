"""Building .cdb scripts from .cre blocks (no generator needed)."""
import datetime as dt
from pathlib import Path

from ifs_dev_mcp import cdb

RULE = "-" * 77


def _table(name, cols):
    sets = "\n".join(f"   Database_SYS.Set_Table_Column(columns_, '{c}', '{t}', 'Y');" for c, t in cols)
    return f"""-- [IFS COMPLETE BLOCK DECLAREEND]
DECLARE
   table_name_ VARCHAR2(30) := '{name}';
   columns_    Database_SYS.ColumnTabType;
   column_     Database_SYS.ColRec;
BEGIN
   Database_SYS.Reset_Column_Table(columns_);
{sets}
   Database_SYS.Create_Or_Replace_Table(table_name_, columns_, '&IFSAPP_DATA', NULL, TRUE);
END;
-- [END IFS COMPLETE BLOCK]
/"""


def _index(name, table, col):
    return f"""-- [IFS COMPLETE BLOCK DECLAREEND]
DECLARE
   index_name_ VARCHAR2(30) := '{name}';
   table_name_ VARCHAR2(30) := '{table}';
   columns_    Database_SYS.ColumnTabType;
BEGIN
   Database_SYS.Reset_Column_Table(columns_);
   Database_SYS.Set_Table_Column(columns_, '{col}');
   Database_SYS.Create_Index(table_name_, index_name_, columns_, 'N', '&IFSAPP_INDEX', NULL, TRUE, TRUE);
END;
-- [END IFS COMPLETE BLOCK]
/"""


def _cre(*sections):
    out = [RULE, "--  Logical unit: ExampleThing", RULE, ""]
    for title, blocks in sections:
        head = "-" * 20 + f" {title} "
        out += [RULE, head + "-" * (77 - len(head)), RULE, ""] + [b + "\n\n" for b in blocks]
    return "\n".join(out)


CORE = _cre(("TABLE DEFINITIONS", [_table("EXAMPLE_THING_TAB", [("THING_NO", "NUMBER"), ("NAME", "VARCHAR2(100)")])]),
            ("INDEX DEFINITIONS", [_index("EXAMPLE_THING_IX1", "EXAMPLE_THING_TAB", "NAME")]))
CUST = _cre(("TABLE DEFINITIONS", [_table("EXAMPLE_THING_TAB", [("THING_NO", "NUMBER"), ("NAME", "VARCHAR2(100)"),
                                                                ("C_NOTE", "VARCHAR2(2000)"), ("C_REGION", "VARCHAR2(10)")])]),
            ("INDEX DEFINITIONS", [_index("EXAMPLE_THING_IX1", "EXAMPLE_THING_TAB", "NAME"),
                                   _index("C_EXAMPLE_THING_IX1", "EXAMPLE_THING_TAB", "C_REGION")]))


def test_parse_reads_sections_names_and_columns():
    blocks = cdb.parse(CUST.replace("\n", "\r\n"))
    assert [(b.section, b.name) for b in blocks] == [
        ("TABLE DEFINITIONS", "EXAMPLE_THING_TAB"),
        ("INDEX DEFINITIONS", "EXAMPLE_THING_IX1"),
        ("INDEX DEFINITIONS", "C_EXAMPLE_THING_IX1"),
    ]
    assert list(blocks[0].columns) == ["THING_NO", "NAME", "C_NOTE", "C_REGION"]


def test_core_table_gets_only_cust_additions():
    new, skipped = cdb.changes(cdb.parse(CUST), cdb.parse(CORE), [])
    assert [b.name for b in new] == ["EXAMPLE_THING_TAB", "C_EXAMPLE_THING_IX1"]
    assert list(new[0].columns) == ["C_NOTE", "C_REGION"]
    assert not any("'NAME'" in ln for ln in new[0].lines)
    assert skipped == {}


def test_what_an_existing_cdb_creates_is_left_out():
    done = [(Path("010126_Note_Example.cdb"), cdb.parse(_cre(("TABLE DEFINITIONS", [_table("EXAMPLE_THING_TAB", [("C_NOTE", "VARCHAR2(2000)")])]))))]
    new, skipped = cdb.changes(cdb.parse(CUST), cdb.parse(CORE), done)
    assert list(new[0].columns) == ["C_REGION"]
    assert skipped == {"010126_Note_Example.cdb": ["C_NOTE"]}
    # Everything already scripted: nothing left.
    done.append((Path("010226_Region_Example.cdb"), cdb.parse(_cre(
        ("TABLE DEFINITIONS", [_table("EXAMPLE_THING_TAB", [("C_REGION", "VARCHAR2(10)")])]),
        ("INDEX DEFINITIONS", [_index("C_EXAMPLE_THING_IX1", "EXAMPLE_THING_TAB", "C_REGION")])))))
    assert cdb.changes(cdb.parse(CUST), cdb.parse(CORE), done)[0] == []


def test_new_table_keeps_everything_and_renders_like_the_workspace():
    new, _ = cdb.changes(cdb.parse(CORE), None, [])
    day = dt.date(2026, 12, 15)
    name = cdb.file_name("Example thing", "EXAMPLE", day)
    assert name == "121526_ExampleThing_Example.cdb"
    text = cdb.render(new, name, "EXAMPLE", "added EXAMPLE_THING_TAB", day)
    lines = text.splitlines()
    assert lines[1] == "--  Module : EXAMPLE" and lines[3] == f"--  File   : {name}"
    assert "--  121526  SIGN    added EXAMPLE_THING_TAB" in lines
    assert text.count("-------------------- TABLE DEFINITIONS ---") == 1
    assert text.count("-------------------- INDEX DEFINITIONS ---") == 1
    assert "'THING_NO'" in text and "EXAMPLE_THING_IX1" in text
    assert cdb.parse(text)[0].columns.keys() == {"THING_NO", "NAME"}


def test_changed_core_column_is_reported():
    wider = CUST.replace("'NAME', 'VARCHAR2(100)'", "'NAME', 'VARCHAR2(200)'")
    assert cdb.changed_from_core(cdb.parse(wider), cdb.parse(CORE)) == ["NAME"]


def test_history_line_is_signed_when_sign_is_set():
    new, _ = cdb.changes(cdb.parse(CORE), None, [])
    day = dt.date(2026, 12, 15)
    signed = cdb.render(new, "x.cdb", "EXAMPLE", "added EXAMPLE_THING_TAB", day, sign="JoDoe")
    assert "--  121526  JoDoe   added EXAMPLE_THING_TAB" in signed.splitlines()
    unsigned = cdb.render(new, "x.cdb", "EXAMPLE", "added EXAMPLE_THING_TAB", day, sign="  ")
    assert "--  121526  SIGN    added EXAMPLE_THING_TAB" in unsigned.splitlines()


# -- one .cdb per feature --

def _group(cre_text, base=None):
    return cdb.changes(cdb.parse(cre_text), cdb.parse(base) if base else None, [])[0]


PARENT = _cre(("TABLE DEFINITIONS", [_table("C_EXAMPLE_LINE_TAB", [("LINE_NO", "NUMBER")])]),
              ("INDEX DEFINITIONS", [_index("C_EXAMPLE_LINE_PK", "C_EXAMPLE_LINE_TAB", "LINE_NO")]))
CHILD = _cre(("TABLE DEFINITIONS", [_table("C_EXAMPLE_TAG_TAB", [("LINE_NO", "NUMBER"), ("TAG_NO", "NUMBER")])]),
             ("INDEX DEFINITIONS", [_index("C_EXAMPLE_TAG_PK", "C_EXAMPLE_TAG_TAB", "TAG_NO")]))


def test_several_entities_render_table_then_its_indexes_in_order():
    day = dt.date(2026, 12, 15)
    blocks = _group(PARENT) + _group(CHILD)
    text = cdb.render(blocks, "121526_Example_Example.cdb", "EXAMPLE",
                      ["added C_EXAMPLE_LINE_TAB", "added C_EXAMPLE_TAG_TAB"], day)
    lines = text.splitlines()
    i = lines.index("--  121526  SIGN    added C_EXAMPLE_LINE_TAB")
    assert lines[i + 1] == "--  121526  SIGN    added C_EXAMPLE_TAG_TAB"
    assert [(b.section, b.name) for b in cdb.parse(text)] == [
        ("TABLE DEFINITIONS", "C_EXAMPLE_LINE_TAB"), ("INDEX DEFINITIONS", "C_EXAMPLE_LINE_PK"),
        ("TABLE DEFINITIONS", "C_EXAMPLE_TAG_TAB"), ("INDEX DEFINITIONS", "C_EXAMPLE_TAG_PK"),
    ]


def test_extend_adds_columns_to_the_tables_own_block_and_new_tables_at_the_end():
    day = dt.date(2026, 12, 15)
    old = cdb.render(_group(PARENT), "120126_Example_Example.cdb", "EXAMPLE", "added C_EXAMPLE_LINE_TAB",
                     dt.date(2026, 12, 1)).replace("\n", "\r\n")
    wider = _cre(("TABLE DEFINITIONS", [_table("C_EXAMPLE_LINE_TAB", [("LINE_NO", "NUMBER"), ("C_NOTE", "VARCHAR2(200)")])]),
                 ("INDEX DEFINITIONS", [_index("C_EXAMPLE_LINE_PK", "C_EXAMPLE_LINE_TAB", "LINE_NO"),
                                        _index("C_EXAMPLE_LINE_IX1", "C_EXAMPLE_LINE_TAB", "C_NOTE")]))
    done = [(Path("120126_Example_Example.cdb"), cdb.parse(old))]
    line_new, skipped = cdb.changes(cdb.parse(wider), None, done)
    assert skipped == {"120126_Example_Example.cdb": ["LINE_NO", "C_EXAMPLE_LINE_PK"]}
    tag_new, _ = cdb.changes(cdb.parse(CHILD), None, done)
    text, where = cdb.extend(old, [line_new, tag_new], ["added c_note to C_EXAMPLE_LINE_TAB",
                                                         "added C_EXAMPLE_TAG_TAB"], day, sign="JoDoe")
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")
    lines = text.split("\r\n")
    # Newest history first, above the earlier line.
    h = lines.index("--  121526  JoDoe   added c_note to C_EXAMPLE_LINE_TAB")
    assert lines[h + 1] == "--  121526  JoDoe   added C_EXAMPLE_TAG_TAB"
    assert lines[h + 2] == "--  120126  SIGN    added C_EXAMPLE_LINE_TAB"
    blocks = cdb.parse(text)
    assert [(b.section, b.name) for b in blocks] == [
        ("TABLE DEFINITIONS", "C_EXAMPLE_LINE_TAB"), ("INDEX DEFINITIONS", "C_EXAMPLE_LINE_PK"),
        ("INDEX DEFINITIONS", "C_EXAMPLE_LINE_IX1"),
        ("TABLE DEFINITIONS", "C_EXAMPLE_TAG_TAB"), ("INDEX DEFINITIONS", "C_EXAMPLE_TAG_PK"),
    ]
    assert list(blocks[0].columns) == ["LINE_NO", "C_NOTE"]
    assert len(where) == 4 and "C_NOTE" in where[1]
    # The file is redeployable as it grows: a second pass adds nothing.
    assert cdb.changes(cdb.parse(wider), None, [(Path("x.cdb"), blocks)])[0] == []


def test_extend_keeps_later_tables_in_their_section():
    """A file with several tables in one TABLE DEFINITIONS section: an index added for the first
    table must not pull the second table into the index section."""
    two = _cre(("TABLE DEFINITIONS", [_table("C_A_TAB", [("A", "NUMBER")]), _table("C_B_TAB", [("B", "NUMBER")])]))
    added = [cdb.parse(_cre(("INDEX DEFINITIONS", [_index("C_A_IX1", "C_A_TAB", "A")])))[0]]
    text, _ = cdb.extend(two, [added], ["added C_A_IX1"], dt.date(2026, 12, 15))
    assert [(b.section, b.name) for b in cdb.parse(text)] == [
        ("TABLE DEFINITIONS", "C_A_TAB"), ("INDEX DEFINITIONS", "C_A_IX1"), ("TABLE DEFINITIONS", "C_B_TAB"),
    ]


def test_redefined_column_is_reported():
    done = [(Path("120126_Example_Example.cdb"), cdb.parse(PARENT))]
    wider = PARENT.replace("'LINE_NO', 'NUMBER'", "'LINE_NO', 'VARCHAR2(10)'")
    assert cdb.redefined(cdb.parse(wider), None, done) == [("LINE_NO", "120126_Example_Example.cdb")]
    assert cdb.redefined(cdb.parse(PARENT), None, done) == []


def test_feature_file_is_found_by_description(tmp_path):
    for n in ("120126_PlcIntegration_Example.cdb", "121026_PlcIntegration_Example.cdb", "121526_Other_Example.cdb"):
        (tmp_path / n).write_text("")
    found, others = cdb.feature_file(tmp_path, "Plc integration", "EXAMPLE")
    assert found.name == "121026_PlcIntegration_Example.cdb"
    assert [p.name for p in others] == ["120126_PlcIntegration_Example.cdb"]
    assert cdb.feature_file(tmp_path, "Missing", "EXAMPLE") == (None, [])
