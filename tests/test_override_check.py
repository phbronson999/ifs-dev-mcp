"""generate shows the dependency map's bad-override report only when generation fails."""
from ifs_dev_mcp import server
from ifs_dev_mcp.depmap import DepmapError

REPORT = "The dependency map found 2 @Override/@Overtake method(s) in X-Cust.plsql ..."
FAILED = "Generated 0 file(s) in 1.0s into gen (shadow mode)\nErrors:\n  ERROR : Method A overrides, but ..."
OK = "Generated 3 file(s) in 1.0s into gen (shadow mode)\n  db/x/X.api  (10 bytes)"


async def _gen(text):
    return text


async def _check(monkeypatch, path, out, report=REPORT, fail=False):
    async def bad_overrides(_path):
        if fail:
            raise DepmapError("ifsdep-ai not found")
        return report

    monkeypatch.setattr(server.depmap, "bad_overrides", bad_overrides)
    return await server._with_override_check(path, _gen(out))


async def test_report_comes_first_when_generation_fails(monkeypatch):
    out = await _check(monkeypatch, "X-Cust.plsql", FAILED)
    assert out.startswith(REPORT) and out.endswith(FAILED)


async def test_report_dropped_when_generation_succeeds(monkeypatch):
    # The generator found every base, so the dependency map missed one: don't confuse the agent.
    assert await _check(monkeypatch, "X-Cust.plsvc", OK) == OK


async def test_other_files_and_missing_depmap_just_generate(monkeypatch):
    assert await _check(monkeypatch, "X-Cust.entity", FAILED) == FAILED
    assert await _check(monkeypatch, "X-Cust.plsql", FAILED, fail=True) == FAILED
