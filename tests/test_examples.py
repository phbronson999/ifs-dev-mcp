import dataclasses

import pytest

from ifs_dev_mcp import config
from ifs_dev_mcp.examples import Examples, ExamplesError


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, "utf-8")


@pytest.fixture
def ex(tmp_path):
    cust, core = tmp_path / "ws", tmp_path / "core"
    _write(cust, "order/source/order/database/CustomerOrder-Cust.plsql", "x\n@Override\nPROCEDURE Check_Insert___ (\n")
    _write(core, "order/source/order/database/CustomerOrder.plsql", "@Override\nPROCEDURE Check_Insert___ (\n")
    _write(core, "purch/source/purch/database/PurchaseOrder.plsql", "a\n@Override\nPROCEDURE Check_Insert___ (\n")
    _write(core, "mromfg/source/mromfg/database/Thing.plsql", "@Override\nPROCEDURE Check_Insert___ (\n")
    _write(core, "order/model/order/CustomerOrder.entity", "<DB_IMPLEMENTATION>lookup</DB_IMPLEMENTATION>\n")
    ss = tmp_path / "solutionset.yaml"
    ss.write_text("coreComponents:\n  order: true\n  purch: true\n  mromfg: false\n", "utf-8")
    s = dataclasses.replace(config.Settings(), cust=str(cust), core=str(core), solution_set=str(ss))
    return Examples(s)


def test_counts_cust_then_core_and_skips_solution_set(ex):
    out = ex.find(r"^PROCEDURE Check_Insert___", file_type="plsql")
    lines = out.splitlines()
    assert lines[0].startswith("Cust workspace: 1 match(es) in 1 file(s)")
    assert lines[1].startswith("Core: 2 match(es) in 2 file(s) across 2 component(s)")
    assert "mromfg" not in out
    assert out.index("[Cust workspace]") < out.index("[Core]")
    assert ">3| PROCEDURE Check_Insert___ (" in out


def test_core_keeps_slots_when_cust_has_hits(ex):
    out = ex.find("Check_Insert___", file_type="plsql", limit=1)
    assert "[Core]" in out  # limit 1 still reserves a slot for Core


def test_file_type_glob_and_scope(ex):
    out = ex.find("Check_Insert___", file_type="*-Cust.plsql", scope="both")
    assert "Core: 0 match(es)" in out
    out = ex.find("<DB_IMPLEMENTATION>lookup", file_type="entity", scope="core")
    assert "Cust workspace" not in out and "Core: 1 match(es)" in out


def test_bad_input(ex):
    with pytest.raises(ExamplesError):
        ex.find("(", file_type="plsql")
    with pytest.raises(ExamplesError):
        ex.find("x", file_type="nope")
