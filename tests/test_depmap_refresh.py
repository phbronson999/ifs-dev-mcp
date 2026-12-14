"""The dependency index follows Cust edits. Uses a tiny Core/Cust so a rebuild takes a second."""
import dataclasses
import os
import subprocess
import time

import pytest

from ifs_dev_mcp import config
from ifs_dev_mcp.depmap import Depmap

S = config.load()
pytestmark = pytest.mark.skipif(
    not S.ifsdep_ai or not os.path.isfile(S.ifsdep_ai), reason="ifsdep-ai not configured"
)

CORE_PLSQL = """layer Core;

FUNCTION Get_Name (
   id_ IN VARCHAR2 ) RETURN VARCHAR2
IS
BEGIN
   RETURN id_;
END Get_Name;
"""
CUST_PLSQL = """layer Cust;

PROCEDURE C_Do_It (
   id_ IN VARCHAR2 )
IS
   name_ VARCHAR2(100);
BEGIN
   {body}
END C_Do_It;
"""


def _w(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, "utf-8")


@pytest.fixture
def dm(tmp_path):
    core, cust, out = tmp_path / "core", tmp_path / "cust", tmp_path / "depmap"
    _w(core / "alpha/deploy.ini", "[Connections]\n")
    _w(core / "alpha/source/alpha/database/AlphaThing.plsql", CORE_PLSQL)
    _w(cust / "example/deploy.ini", "[Connections]\n")
    util = cust / "example/source/example/database/CExampleUtil.plsql"
    _w(util, CUST_PLSQL.format(body="NULL;"))
    out.mkdir()
    subprocess.run(
        [S.ifsdep_ai, "init", "--core", str(core), "--cust", str(cust), "--workspace", str(out)],
        check=True, capture_output=True,
    )
    s = dataclasses.replace(S, core=str(core), cust=str(cust), ifsdep_index=str(out / "ifsdep-ai.idx"))
    return Depmap(s), util


async def test_findings_wait_for_rebuild_after_cust_edit(dm):
    d, util = dm
    assert "0 findings" in await d.findings(rule="CONNECTION_MISSING")
    time.sleep(0.05)  # make sure the mtime moves
    _w(util, CUST_PLSQL.format(body="name_ := Alpha_Thing_API.Get_Name(id_);"))
    out = await d.findings(rule="CONNECTION_MISSING")
    assert "Waited" in out
    assert "EXAMPLE" in out and "ALPHA" in out, out
    assert "being rebuilt" not in out


async def test_queries_note_a_running_rebuild(dm):
    d, util = dm
    await d.status()  # first check: index is current
    _w(util, CUST_PLSQL.format(body="name_ := Alpha_Thing_API.Get_Name(id_);"))
    out = await d.query("find", "C_Do_It")
    assert "C_Do_It" in out
    if d.rebuild_task and not d.rebuild_task.done():
        assert "being rebuilt" in out and "CExampleUtil.plsql" in out
    await d.wait_for_rebuild()
    assert "being rebuilt" not in await d.query("find", "C_Do_It")
    await d.close()
