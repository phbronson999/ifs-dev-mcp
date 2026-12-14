"""Code generator tests against the real JAR/Java/Core. Skipped when they aren't configured.

Each test uses its own small workspace (shadow mode), so the real Cust workspace is never touched.
"""
import dataclasses

import pytest

from ifs_dev_mcp import config
from ifs_dev_mcp.codegen import Codegen

S = config.load()
NOT_CONFIGURED = [p for p in S.problems() if not p.startswith(("ifsdep", "index", "docs"))]
pytestmark = pytest.mark.skipif(bool(NOT_CONFIGURED), reason="code generator not configured")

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
