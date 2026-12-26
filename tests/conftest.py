"""Fail fast if the tests would exercise a different checkout than the one they live in.

The .venv has an editable install pointing at the main checkout, so pytest run from a
git worktree without PYTHONPATH silently imports (and tests) the main checkout's code.
"""
from pathlib import Path

import ifs_dev_mcp
import pytest

_repo_src = (Path(__file__).resolve().parents[1] / "src").resolve()
_imported = Path(ifs_dev_mcp.__file__).resolve()

if _repo_src not in _imported.parents:
    pytest.exit(
        f"ifs_dev_mcp was imported from {_imported.parent}, not from {_repo_src / 'ifs_dev_mcp'}. "
        f"The tests would check the wrong code. Set PYTHONPATH={_repo_src} "
        "(for example when running from a git worktree) and run pytest again.",
        returncode=2,
    )
