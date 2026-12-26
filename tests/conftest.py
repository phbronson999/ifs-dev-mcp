"""Fail fast if the tests would exercise a different checkout than the one they live in.

The .venv has an editable install pointing at the main checkout, so pytest run from a
git worktree without PYTHONPATH silently imports (and tests) the main checkout's code.

Tests that check what the tools write don't use the user's design preferences or sign: in
process they use `config.load()` with those cleared, and a server under test gets
`isolated_env`.

A run that ends with fewer tests reported than were selected fails, and says so on its last
line (two full runs once reported "58 passed" of 113 with nothing else shown).
"""
import json
import os
from pathlib import Path

import ifs_dev_mcp
import pytest

from ifs_dev_mcp import config

_repo_src = (Path(__file__).resolve().parents[1] / "src").resolve()
_imported = Path(ifs_dev_mcp.__file__).resolve()

if _repo_src not in _imported.parents:
    pytest.exit(
        f"ifs_dev_mcp was imported from {_imported.parent}, not from {_repo_src / 'ifs_dev_mcp'}. "
        f"The tests would check the wrong code. Set PYTHONPATH={_repo_src} "
        "(for example when running from a git worktree) and run pytest again.",
        returncode=2,
    )


def _toml_value(v) -> str:
    # JSON strings and lists of strings are valid TOML too.
    return json.dumps(v)


@pytest.fixture
def isolated_env(tmp_path):
    """The environment for a server under test: the user's settings (paths, generator) in a
    config file of their own, without the user's `[preferences]` or `sign`, which would change
    what the tools write."""
    s = config.load()
    cfg = tmp_path / "isolated-config.toml"
    cfg.write_text("".join(f"{k} = {_toml_value(v)}\n" for k, v in vars(s).items()
                           if k not in ("preferences", "sign")), "utf-8")
    return {**os.environ, "PYTHONPATH": str(_repo_src), "IFS_DEV_MCP_CONFIG": str(cfg), "IFS_DEV_MCP_SIGN": ""}


_RESULTS = ("passed", "failed", "skipped", "xfailed", "xpassed", "error")


def _ran(config) -> tuple[int, int] | None:
    tr = config.pluginmanager.get_plugin("terminalreporter")
    session = getattr(config, "_ifs_session", None)
    if tr is None or session is None or config.option.collectonly:
        return None
    ran = {r.nodeid for k in _RESULTS for r in tr.stats.get(k, []) if getattr(r, "nodeid", None)}
    return len(ran), len(session.items)


def pytest_sessionstart(session):
    session.config._ifs_session = session


def pytest_sessionfinish(session, exitstatus):
    counts = _ran(session.config)
    if counts and counts[0] < counts[1] and exitstatus == 0 and not session.shouldstop:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_unconfigure(config):
    counts = _ran(config)
    if counts and counts[0] < counts[1]:
        tr = config.pluginmanager.get_plugin("terminalreporter")
        tr.write_line(f"INCOMPLETE RUN: only {counts[0]} of {counts[1]} selected tests reported a result. "
                      "Look above for an interruption (KeyboardInterrupt, Exit) and run again.", red=True, bold=True)
