"""Find real examples of an IFS construct: Cust workspace first, then Core.

Plain Python (no ripgrep needed). Core is read-only, so its file list is cached for the
session; the Cust workspace is walked on every call because the agent edits it.

Usage counts matter as much as the examples: if a pattern is used in Core, it's valid, and
how often it's used shows how common it is.
"""
from __future__ import annotations

import fnmatch
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings
from .coreview import read_solution_set

SKIP_DIRS = {".git", ".vscode", ".idea", "node_modules"}
# File types the agent writes (or reads for reference). Keys are what `file_type` accepts.
FILE_TYPES = {
    "entity": (".entity",),
    "enumeration": (".enumeration",),
    "utility": (".utility",),
    "plsql": (".plsql",),
    "plsvc": (".plsvc",),
    "views": (".views",),
    "storage": (".storage",),
    "projection": (".projection",),
    "client": (".client",),
    "fragment": (".fragment",),
    "ins": (".ins",),
    "cdb": (".cdb",),
    "upg": (".upg",),
    "ini": (".ini",),
}
ALL_SUFFIXES = tuple(s for v in FILE_TYPES.values() for s in v)


class ExamplesError(Exception):
    pass


@dataclass
class Hit:
    path: Path
    component: str
    lines: list[int]  # 1-based line numbers of matches


@dataclass
class ScopeResult:
    name: str
    root: Path
    hits: list[Hit] = field(default_factory=list)

    @property
    def matches(self) -> int:
        return sum(len(h.lines) for h in self.hits)


def _walk(root: Path, skip_components: set[str]) -> list[tuple[str, Path]]:
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        if not rel.parts:
            dirnames[:] = [d for d in dirnames if d.lower() not in skip_components]
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        comp = rel.parts[0].lower() if rel.parts else ""
        for name in filenames:
            if name.lower().endswith(ALL_SUFFIXES):
                out.append((comp, Path(dirpath) / name))
    return out


def _file_filter(file_type: str | None):
    if not file_type:
        return lambda name: True
    ft = file_type.strip().lower().lstrip(".")
    if ft in FILE_TYPES:
        suffixes = FILE_TYPES[ft]
        return lambda name: name.lower().endswith(suffixes)
    if any(ch in file_type for ch in "*?["):  # a glob such as *-Cust.plsql
        pat = file_type.lower()
        return lambda name: fnmatch.fnmatch(name.lower(), pat)
    raise ExamplesError(
        f"unknown file_type {file_type!r}: use one of {', '.join(FILE_TYPES)} or a glob such as '*-Cust.plsql'"
    )


class Examples:
    def __init__(self, settings: Settings):
        self.s = settings
        self._core_files: list[tuple[str, Path]] | None = None
        self.excluded: set[str] = set()

    def _core(self) -> list[tuple[str, Path]]:
        if self._core_files is None:
            ss = self.s.solution_set
            if ss and ss.lower() != "none" and Path(ss).is_file():
                self.excluded = {c for c, on in read_solution_set(Path(ss)).items() if not on}
            self._core_files = _walk(Path(self.s.core), self.excluded)
        return self._core_files

    def _scopes(self, scope: str) -> list[tuple[str, Path, list[tuple[str, Path]]]]:
        scope = scope.lower()
        if scope not in ("both", "cust", "core"):
            raise ExamplesError("scope must be 'both', 'cust' or 'core'")
        out = []
        if scope in ("both", "cust") and self.s.cust and Path(self.s.cust).is_dir():
            out.append(("Cust workspace", Path(self.s.cust), _walk(Path(self.s.cust), set())))
        if scope in ("both", "core") and self.s.core and Path(self.s.core).is_dir():
            out.append(("Core", Path(self.s.core), self._core()))
        if not out:
            raise ExamplesError("neither the Cust workspace nor Core is configured")
        return out

    def search(self, pattern: str, file_type: str | None, scope: str, case_sensitive: bool) -> list[ScopeResult]:
        try:
            rx = re.compile(pattern, re.MULTILINE | (0 if case_sensitive else re.IGNORECASE))
        except re.error as e:
            raise ExamplesError(f"bad regular expression: {e}") from e
        keep = _file_filter(file_type)
        results = []
        for name, root, files in self._scopes(scope):
            res = ScopeResult(name, root)
            for comp, path in files:
                if not keep(path.name):
                    continue
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if not rx.search(text):
                    continue
                lines = [i for i, ln in enumerate(text.splitlines(), 1) if rx.search(ln)]
                if not lines:  # the match spans lines; point at its start
                    m = rx.search(text)
                    lines = [text.count("\n", 0, m.start()) + 1]
                res.hits.append(Hit(path, comp, lines))
            results.append(res)
        return results

    def find(
        self,
        pattern: str,
        file_type: str | None = None,
        scope: str = "both",
        limit: int = 8,
        context: int = 3,
        case_sensitive: bool = False,
    ) -> str:
        results = self.search(pattern, file_type, scope, case_sensitive)
        out = []
        for r in results:
            comps = Counter(h.component for h in r.hits)
            line = f"{r.name}: {r.matches:,} match(es) in {len(r.hits):,} file(s)"
            if comps:
                top = ", ".join(f"{c} {n}" for c, n in comps.most_common(8))
                more = f", +{len(comps) - 8} more" if len(comps) > 8 else ""
                line += f" across {len(comps)} component(s) (files per component: {top}{more})"
            out.append(line)
        if any(r.name == "Core" for r in results) and self.excluded:
            out.append(f"(Core components left out by the solution set are not searched: {len(self.excluded)})")

        # Examples: Cust first, then Core; spread over components; one excerpt per file.
        # Core is the authority, so when both have hits, keep about a third of the slots for Core.
        picked: list[tuple[str, Hit]] = []
        with_hits = [r for r in results if r.hits]
        reserve = (limit + 2) // 3 if len(with_hits) == 2 else 0
        for r in with_hits:
            cap = limit - reserve if r is with_hits[0] else limit
            by_comp: dict[str, list[Hit]] = {}
            for h in sorted(r.hits, key=lambda h: str(h.path).lower()):
                by_comp.setdefault(h.component, []).append(h)
            while len(picked) < cap and any(by_comp.values()):
                for comp in list(by_comp):
                    if by_comp[comp] and len(picked) < cap:
                        picked.append((r.name, by_comp[comp].pop(0)))
        if not picked:
            out.append("No examples found.")
            return "\n".join(out)
        for scope_name, h in picked:
            text = h.path.read_text(encoding="utf-8", errors="replace").splitlines()
            first = h.lines[0]
            lo, hi = max(1, first - context), min(len(text), first + context)
            extra = f" (+{len(h.lines) - 1} more in this file)" if len(h.lines) > 1 else ""
            out.append(f"\n[{scope_name}] {h.path}:{first}{extra}")
            width = len(str(hi))
            for i in range(lo, hi + 1):
                mark = ">" if i in h.lines else " "
                out.append(f"{mark}{i:>{width}}| {text[i - 1]}")
        return "\n".join(out)
