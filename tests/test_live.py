"""Tests against the real configured environment. Skipped when it isn't set up."""
import pytest

from ifs_dev_mcp import config
from ifs_dev_mcp.depmap import Depmap

S = config.load()
pytestmark = pytest.mark.live


@pytest.mark.skipif(any(p.startswith(("ifsdep", "index")) for p in S.problems()) or not S.ifsdep_index, reason="ifsdep-ai not configured")
async def test_depmap_status():
    out = await Depmap(S).status()
    assert "units" in out
