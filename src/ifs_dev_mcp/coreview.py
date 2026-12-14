"""A view of the Core checkout that holds only the components in the customer's solution set.

The code generator treats a component as installed when its folder exists in the Core
location. `@DynamicComponentDependency X` code is kept for every component it finds, so
generating against the full Core checkout adds code for components the customer doesn't
have, and the output differs from Developer Studio's. Developer Studio follows the
solution set (`customer-baseline/fndbas/solutionset.yaml`), so we do the same.

The view is a folder of directory junctions (no admin rights needed, nothing is copied).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path

from .config import DATA_DIR


def read_solution_set(path: Path) -> dict[str, bool]:
    """`coreComponents:` block of solutionset.yaml as {component: enabled}."""
    out: dict[str, bool] = {}
    in_core = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if re.match(r"^\S", line):
            in_core = line.strip() == "coreComponents:"
            continue
        m = re.match(r"^\s+([A-Za-z0-9_]+):\s*(true|false)\s*$", line)
        if in_core and m:
            out[m.group(1).lower()] = m.group(2) == "true"
    return out


def _link_dir(link: Path, target: Path) -> None:
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def _remove_view(view: Path) -> None:
    # Junctions must be removed as links, never walked into.
    # The view only ever holds top-level junctions/symlinks and plain files, so nothing here
    # recurses: a junction is removed with rmdir (which drops the link, not the target).
    for entry in view.iterdir():
        if entry.is_junction():
            os.rmdir(entry)
        elif entry.is_symlink() or entry.is_file():
            entry.unlink()
        else:
            raise RuntimeError(f"unexpected folder in core view, not removing: {entry}")
    view.rmdir()


def core_view(core: Path, solution_set: Path) -> tuple[Path, list[str]]:
    """Build (or reuse) the view. Returns (view folder, components left out)."""
    components = read_solution_set(solution_set)
    excluded = sorted(c for c, on in components.items() if not on)
    key = hashlib.sha1(
        (str(core.resolve()) + "|" + ",".join(excluded)).encode()
    ).hexdigest()[:12]
    root = DATA_DIR / "core-view"
    view = root / key
    marker = view / ".ifs-dev-mcp-view"
    if marker.is_file():
        return view, excluded
    root.mkdir(parents=True, exist_ok=True)
    for old in root.iterdir():  # one view at a time
        if old.is_dir():
            _remove_view(old)
    tmp = root / (key + ".tmp")
    if tmp.exists():
        _remove_view(tmp)
    tmp.mkdir()
    skip = set(excluded)
    for entry in core.iterdir():
        if entry.name.lower() in skip:
            continue
        if entry.is_dir():
            _link_dir(tmp / entry.name, entry)
        else:
            shutil.copy2(entry, tmp / entry.name)
    (tmp / ".ifs-dev-mcp-view").write_text(
        f"core={core}\nsolution_set={solution_set}\nexcluded={','.join(excluded)}\n", "utf-8"
    )
    tmp.rename(view)
    return view, excluded
