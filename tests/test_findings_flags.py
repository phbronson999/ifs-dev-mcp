"""The findings tool shows Cust findings by default and Core ones on request, with any ifsdep-ai version."""
from ifs_dev_mcp import config
from ifs_dev_mcp.depmap import Depmap


def _depmap(monkeypatch, knows_all: bool):
    d = Depmap(config.load())
    calls = []

    async def run(*args, **_):
        calls.append(list(args))
        if "--all" in args and not knows_all:
            return "unknown argument: --all\nusage: ..."
        return "3 findings"

    async def nothing(*_, **__):
        return False

    monkeypatch.setattr(d, "_check", lambda: None)
    monkeypatch.setattr(d, "_freshness", nothing)
    monkeypatch.setattr(d, "wait_for_rebuild", nothing)
    monkeypatch.setattr(d, "_note", lambda: "")
    monkeypatch.setattr(d, "run", run)
    return d, calls


async def test_cust_only_by_default(monkeypatch):
    d, calls = _depmap(monkeypatch, knows_all=True)
    assert await d.findings(rule="UNRESOLVED_CALL") == "3 findings"
    assert calls == [["findings", "--rule", "UNRESOLVED_CALL", "--cust"]]


async def test_include_core_passes_all(monkeypatch):
    d, calls = _depmap(monkeypatch, knows_all=True)
    assert await d.findings(include_core=True) == "3 findings"
    assert calls == [["findings", "--all"]]


async def test_include_core_on_older_ifsdep_ai(monkeypatch):
    d, calls = _depmap(monkeypatch, knows_all=False)
    assert await d.findings(include_core=True, limit=5) == "3 findings"
    assert calls == [["findings", "--limit", "5", "--all"], ["findings", "--limit", "5"]]
