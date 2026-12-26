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
