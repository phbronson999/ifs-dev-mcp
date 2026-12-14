import os
from pathlib import Path

import pytest

from ifs_dev_mcp import coreview
from ifs_dev_mcp.codegen import WorkspaceTracker, from_uri, to_uri


def test_uri_roundtrip(tmp_path):
    p = tmp_path / "a b" / "X-Cust.entity"
    u = to_uri(p)
    assert u.startswith("file:///")
    assert from_uri(u).resolve() == p.resolve()


def test_shadow_tracker(tmp_path):
    src, dst = tmp_path / "ws", tmp_path / "shadow"
    (src / "c" / "model").mkdir(parents=True)
    f = src / "c" / "model" / "A-Cust.entity"
    f.write_text("one", "utf-8")
    (src / ".git").mkdir()
    (src / ".git" / "HEAD").write_text("x", "utf-8")
    t = WorkspaceTracker(src, dst)
    first = t.sync()
    assert (dst / "c" / "model" / "A-Cust.entity").read_text("utf-8") == "one"
    assert not (dst / ".git").exists()
    assert [c[1] for c in first] == [1]
    assert t.sync() == []
    f.write_text("two!", "utf-8")
    ch = t.sync()
    assert ch == [(dst / "c" / "model" / "A-Cust.entity", 2)]
    f.unlink()
    assert t.sync()[0][1] == 3
    assert not (dst / "c" / "model" / "A-Cust.entity").exists()
    with pytest.raises(Exception):
        t.map_path(tmp_path / "elsewhere.entity")


def test_in_place_tracker(tmp_path):
    (tmp_path / "A.entity").write_text("x", "utf-8")
    t = WorkspaceTracker(tmp_path, None)
    assert t.sync() == []
    (tmp_path / "B.entity").write_text("y", "utf-8")
    assert t.sync() == [(tmp_path / "B.entity", 1)]
    assert t.map_path(tmp_path / "A.entity") == tmp_path / "A.entity"


def test_solution_set_and_view(tmp_path, monkeypatch):
    ss = tmp_path / "solutionset.yaml"
    ss.write_text(
        "solutionSetId: X\ncoreComponents:\n  accrul: true\n  mromfg: false\ncustomComponents:\n  foo: false\n",
        "utf-8",
    )
    assert coreview.read_solution_set(ss) == {"accrul": True, "mromfg": False}
    core = tmp_path / "core"
    for c in ("accrul", "mromfg", "other"):
        (core / c).mkdir(parents=True)
        (core / c / "keep.txt").write_text(c, "utf-8")
    (core / "readme.txt").write_text("r", "utf-8")
    monkeypatch.setattr(coreview, "DATA_DIR", tmp_path / "data")
    view, excluded = coreview.core_view(core, ss)
    assert excluded == ["mromfg"]
    assert sorted(p.name for p in view.iterdir() if not p.name.startswith(".")) == ["accrul", "other", "readme.txt"]
    assert (view / "accrul" / "keep.txt").read_text("utf-8") == "accrul"
    # A different solution set replaces the view and leaves Core alone.
    ss.write_text("coreComponents:\n  accrul: false\n", "utf-8")
    view2, _ = coreview.core_view(core, ss)
    assert view2 != view and not view.exists()
    assert (core / "accrul" / "keep.txt").exists() and (core / "mromfg" / "keep.txt").exists()
