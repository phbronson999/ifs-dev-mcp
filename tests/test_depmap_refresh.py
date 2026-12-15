"""The dependency index follows Cust edits. Uses a tiny Core/Cust so a rebuild takes a second."""
import dataclasses
import os
import subprocess
import time
from pathlib import Path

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


BAD_OVERRIDES = """layer Cust;

@Override
FUNCTION Get_Name (
   id_ IN VARCHAR2 ) RETURN VARCHAR2
IS
BEGIN
   RETURN super(id_);
END Get_Name;

@Override
FUNCTION Get_Nmae (
   id_ IN VARCHAR2 ) RETURN VARCHAR2
IS
BEGIN
   RETURN super(id_);
END Get_Nmae;

@Overtake Core
PROCEDURE Do_Something_Else___ (
   id_ IN VARCHAR2 )
IS
BEGIN
   NULL;
END Do_Something_Else___;
"""


async def test_every_bad_override_is_reported_at_once(dm):
    d, _ = dm
    cust = d.s.cust
    path = os.path.join(cust, "alpha", "source", "alpha", "database", "AlphaThing-Cust.plsql")
    _w(Path(path), BAD_OVERRIDES)
    out = await d.bad_overrides(path)  # waits for the rebuild that picks up the new file
    assert "found 2 @Override/@Overtake" in out, out
    assert "line 12: @Override Get_Nmae" in out and "line 20: @Overtake Do_Something_Else___" in out, out
    assert "Get_Name has" not in out, out
    # A file with none reports nothing.
    assert await d.bad_overrides(os.path.join(cust, "example", "source", "example", "database", "CExampleUtil.plsql")) == ""
    await d.close()


async def test_rebuild_reads_core_from_the_cache(dm):
    d, util = dm
    index = Path(d.s.ifsdep_index)
    assert (index.parent / "ifsdep-ai.core").is_file()
    await d.findings()
    time.sleep(0.05)
    _w(util, CUST_PLSQL.format(body="name_ := Alpha_Thing_API.Get_Name(id_);"))
    out = await d.findings(rule="CONNECTION_MISSING")
    assert "Waited" in out and "EXAMPLE" in out, out
    assert "Core from the cache" in d.last_build, d.last_build
    assert not (index.parent / "rebuild").exists()
    skill = index.parent / ".claude/skills/ifs-codebase/SKILL.md"
    assert str(index) in skill.read_text("utf-8")


async def test_index_with_another_name_is_rebuilt_with_init(dm):
    d, util = dm
    index = Path(d.s.ifsdep_index)
    other = index.with_name("other.idx")
    index.rename(other)
    d.s = dataclasses.replace(d.s, ifsdep_index=str(other))
    await d.findings()
    time.sleep(0.05)
    _w(util, CUST_PLSQL.format(body="name_ := Alpha_Thing_API.Get_Name(id_);"))
    out = await d.findings(rule="CONNECTION_MISSING")
    assert "Waited" in out and "EXAMPLE" in out, out
    assert "Core from the cache" not in d.last_build
