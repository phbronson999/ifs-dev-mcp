"""Fail fast if the tests would exercise a different checkout than the one they live in.

The .venv has an editable install pointing at the main checkout, so pytest run from a
git worktree without PYTHONPATH silently imports (and tests) the main checkout's code.

Tests that check what the tools write don't use the user's design preferences or sign: in
process they use `config.load()` with those cleared, and a server under test gets
`isolated_env`.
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
