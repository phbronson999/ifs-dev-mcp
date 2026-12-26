"""Code generator tests against the real JAR/Java/Core. Skipped when they aren't configured.

Each test uses its own small workspace (shadow mode), so the real Cust workspace is never touched.
"""
import dataclasses

import pytest

from ifs_dev_mcp import config
from ifs_dev_mcp.codegen import Codegen

# The user's preferences and sign would change what the tools write (see conftest).
S = dataclasses.replace(config.load(), preferences={}, sign="")
NOT_CONFIGURED = [p for p in S.problems() if not p.startswith(("ifsdep", "index", "docs"))]
pytestmark = [pytest.mark.live, pytest.mark.skipif(bool(NOT_CONFIGURED), reason="code generator not configured")]

PLSQL = """\
-----------------------------------------------------------------------------
--
--  Logical unit: CExampleThing
--  Component:    APPSRV
--
-----------------------------------------------------------------------------

layer Cust;

-------------------- PRIVATE DECLARATIONS -----------------------------------

-------------------- LU CUST NEW METHODS -------------------------------------

FUNCTION C_Is_Long___ (
   text_ IN VARCHAR2 ) RETURN BOOLEAN
IS
BEGIN
   IF LENGTH(text_) > 10 THEN
      RETURN TRUE;
{end_if}
   RETURN FALSE;
END C_Is_Long___;
"""


@pytest.fixture
async def gen(tmp_path):
    ws = tmp_path / "workspace"
    (ws / "appsrv" / "source" / "appsrv" / "database").mkdir(parents=True)
    s = dataclasses.replace(S, cust=str(ws), shadow_dir=str(tmp_path / "shadow"), gen_mode="shadow")
    g = Codegen(s)
    yield g, ws / "appsrv" / "source" / "appsrv" / "database" / "CExampleThing-Cust.plsql"
    await g.close()


async def test_generate_stops_on_plsql_syntax_error(gen):
    g, f = gen
    f.write_text(PLSQL.format(end_if=""), "utf-8")  # missing END IF;
    out = await g.generate(str(f))
    assert out.startswith("Not generated"), out
    assert "CExampleThing-Cust.plsql:" in out


async def test_precheck_passes_valid_plsql(gen):
    g, f = gen
    f.write_text(PLSQL.format(end_if="   END IF;"), "utf-8")
    async with g.lock:
        assert await g._precheck(f) == []


async def test_in_place_overwrites_read_only_outputs(tmp_path):
    """Developer Studio marks generated files read-only; in-place generation must still work."""
    import os
    import stat

    from ifs_dev_mcp.scaffold import Scaffold

    ws = tmp_path / "workspace"
    ws.mkdir()
    s = dataclasses.replace(S, cust=str(ws), gen_mode="in-place")
    sc = Scaffold(s)
    r = await sc.file("entity", "CustomerOrder")
    sc.write(r["path"], r["text"])
    g = Codegen(s)
    try:
        assert "Errors:" not in await g.generate(str(r["path"]))
        files = [p for p in (tmp_path / "build" / "gen").rglob("*") if p.is_file()]
        assert files
        for p in files:
            os.chmod(p, stat.S_IREAD)
        before = {p: p.stat().st_mtime_ns for p in files}
        out = await g.generate(str(r["path"]))
        assert "Errors:" not in out and "Generated 0" not in out, out
        assert all(p.stat().st_mtime_ns != before[p] for p in files)
    finally:
        await g.close()
        for p in (tmp_path / "build").rglob("*"):
            if p.is_file():
                os.chmod(p, stat.S_IWRITE | stat.S_IREAD)  # let pytest clean up


async def test_generate_request_still_has_the_tested_shape(gen):
    """The generate request is private to IFS's extension: fail loudly if it changes."""
    from ifs_dev_mcp.codegen import GENERATE_REQUEST, to_uri
    from ifs_dev_mcp.scaffold import Scaffold

    g, f = gen
    sc = Scaffold(g.s)
    r = await sc.file("utility", "CExampleUtil", component="APPSRV")
    sc.write(r["path"], r["text"])
    async with g.lock:
        c = await g._ensure()
        res = await c.request(GENERATE_REQUEST, [to_uri(g.tracker.map_path(r["path"])), str(g.core)], timeout=900)
    assert isinstance(res, dict), res
    assert isinstance(res.get("status"), str), res
    files = res.get("generatedFiles")
    assert isinstance(files, list) and files and all(isinstance(x, str) for x in files), res
