"""Run `ifsdep-ai` (from ifs-dependency-map) queries, and keep its index current.

`ifsdep-ai update` rebuilds the index re-reading only Cust, with Core from the `ifsdep-ai.core` file
next to the index (about 9 seconds on a full 25R1 Core plus Cust with v0.5.4, against about 17 for
`init`). `ifsdep-ai status` takes seconds because it checks every indexed file. So:

- The first query runs `status` once. If the index is out of date, a rebuild starts.
- After that, each query compares the Cust workspace (small, milliseconds to scan) with a
  snapshot taken when the current index was built. Any change starts a background rebuild.
- Rebuilds run `update` on the index itself: ifsdep-ai writes the new index to a temporary file and
  swaps it in when it's done. With an older ifsdep-ai (no `update`), or an index not named
  `ifsdep-ai.idx`, they run `init` into a `rebuild` folder next to the index and swap the result in.
- While a rebuild is pending or running, queries answer from the old index with a note.
  `findings` waits for it by default, because checking just-edited files is its main use.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
from pathlib import Path

from .codegen import _scan
from .config import Settings

QUERY_COMMANDS = ("find", "callers", "callees", "impact", "unit", "trace")


class DepmapError(RuntimeError):
    pass


def _diff(old: dict, new: dict) -> list[str]:
    return sorted({k for k in old.keys() | new.keys() if old.get(k) != new.get(k)})


class Depmap:
    def __init__(self, settings: Settings):
        self.s = settings
        self.roots: dict[str, str] | None = None  # Core/Cust the index was built from
        self.snapshot: dict[str, tuple[int, int]] | None = None  # Cust as the index saw it
        self.rebuild_task: asyncio.Task | None = None
        self.changed: list[str] = []  # Cust files changed since the index was built
        self.last_error = ""
        self.last_build = ""  # ifsdep-ai's output from the last rebuild
        self.lock = asyncio.Lock()

    def _check(self) -> None:
        if not self.s.ifsdep_ai or not Path(self.s.ifsdep_ai).is_file():
            raise DepmapError(f"ifsdep-ai not found: {self.s.ifsdep_ai or '(not set)'}")
        if not self.s.ifsdep_index or not Path(self.s.ifsdep_index).is_file():
            raise DepmapError(
                f"index not found: {self.s.ifsdep_index or '(not set)'}. "
                "The user builds it with `ifsdep-ai init --core <core> --cust <workspace>`."
            )

    async def _exec(self, *args: str, timeout: float = 120) -> tuple[int, str, str]:
        proc = await asyncio.create_subprocess_exec(
            self.s.ifsdep_ai, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise DepmapError(f"ifsdep-ai {args[0]} timed out after {timeout:.0f}s") from None
        except asyncio.CancelledError:  # server shutting down: don't leave the process behind
            proc.kill()
            raise
        return proc.returncode, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")

    async def run(self, *args: str, timeout: float = 120) -> str:
        self._check()
        for attempt in range(10):
            code, out, err = await self._exec(*args, "--index", self.s.ifsdep_index, timeout=timeout)
            # The index file can be locked for a moment while a rebuild swaps it in.
            if not (code and "used by another process" in err) or attempt == 9:
                break
            await asyncio.sleep(0.5)
        text = out
        if code:
            text += "\n" + err
        return text.strip() or "(no output)"

    # -- freshness --

    def _cust(self) -> Path | None:
        c = (self.roots or {}).get("Cust") or self.s.cust
        return Path(c) if c and Path(c).is_dir() else None

    async def _scan_cust(self) -> dict[str, tuple[int, int]]:
        cust = self._cust()
        return await asyncio.to_thread(_scan, cust) if cust else {}

    async def _first_check(self) -> None:
        """Once per session: read the index's roots and whether it's out of date."""
        text = await self.run("status")
        self.roots = dict(re.findall(r"^(Core|Cust): (.+?)\s*$", text, re.M))
        self.snapshot = await self._scan_cust()
        if "OUT OF DATE" in text:
            self.changed = ["files changed before this session (see status)"]
            self._start_rebuild()

    async def _freshness(self) -> None:
        async with self.lock:
            if self.snapshot is None:
                await self._first_check()
                return
            changed = _diff(self.snapshot, await self._scan_cust())
            if not changed:
                return
            if self.rebuild_task is None or self.rebuild_task.done():
                self.changed = changed
                self._start_rebuild()
            else:  # the running build picks these up in its next round
                self.changed = sorted(set(self.changed) | set(changed))

    def _start_rebuild(self) -> None:
        self.last_error = ""
        self.rebuild_task = asyncio.create_task(self._rebuild())

    async def _rebuild(self) -> None:
        while True:
            start = await self._scan_cust()
            try:
                await self._build_once()
            except Exception as e:  # noqa: BLE001
                self.last_error = str(e)
                return
            async with self.lock:
                self.snapshot = start
                self.changed = _diff(start, await self._scan_cust())
                if not self.changed:
                    return
            # Files changed while building: build again.

    async def _build_once(self) -> None:
        target = Path(self.s.ifsdep_index)
        if target.name == "ifsdep-ai.idx":
            code, out, err = await self._exec("update", "--index", str(target), timeout=1200)
            if code == 0:
                self.last_build = out
                return
            if code != 2:  # 2 is a usage error: an ifsdep-ai older than update
                raise DepmapError(f"index rebuild failed: {(err or out).strip()[-500:]}")
        await self._init_into_folder()

    async def _init_into_folder(self) -> None:
        roots = self.roots or {}
        core, cust = roots.get("Core") or self.s.core, roots.get("Cust") or self.s.cust
        target = Path(self.s.ifsdep_index)
        rebuild_dir = target.parent / "rebuild"  # next to the index, so instances don't collide
        if rebuild_dir.exists():
            shutil.rmtree(rebuild_dir)
        rebuild_dir.mkdir(parents=True)
        args = ["init", "--workspace", str(rebuild_dir)]
        if core:
            args += ["--core", core]
        if cust:
            args += ["--cust", cust]
        code, out, err = await self._exec(*args, timeout=1200)
        self.last_build = out
        new_index = rebuild_dir / "ifsdep-ai.idx"
        if code or not new_index.is_file():
            raise DepmapError(f"index rebuild failed: {(err or out).strip()[-500:]}")
        for attempt in range(40):
            try:
                os.replace(new_index, target)
                break
            except PermissionError:  # a query has it open
                if attempt == 39:
                    raise
                await asyncio.sleep(0.25)
        # The generated skill names the index path; point it at the real one.
        skill = rebuild_dir / ".claude" / "skills" / "ifs-codebase" / "SKILL.md"
        if skill.is_file():
            dest = target.parent / ".claude" / "skills" / "ifs-codebase" / "SKILL.md"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(skill.read_text("utf-8").replace(str(new_index), str(target)), "utf-8")
        shutil.rmtree(rebuild_dir, ignore_errors=True)

    def _note(self) -> str:
        if self.last_error:
            return f"\n\n(Note: the dependency index could not be rebuilt: {self.last_error})"
        if self.rebuild_task and not self.rebuild_task.done():
            n = len(self.changed)
            shown = ", ".join(self.changed[:5]) + (f" and {n - 5} more" if n > 5 else "")
            return (
                f"\n\n(Note: the dependency index is being rebuilt after changes to {shown}. "
                "These results come from the previous index and may not include them. "
                "`findings` waits for the rebuild.)"
            )
        return ""

    async def wait_for_rebuild(self, timeout: float = 1200) -> bool:
        task = self.rebuild_task
        if task is None or task.done():
            return False
        await asyncio.wait_for(asyncio.shield(task), timeout)
        return True

    # -- commands --

    async def query(self, command: str, name: str, depth: int | None = None, limit: int | None = None) -> str:
        if command not in QUERY_COMMANDS:
            raise DepmapError(f"unknown command {command!r}")
        self._check()
        await self._freshness()
        args = [command, name]
        if depth is not None:
            args += ["--depth", str(depth)]
        if limit is not None:
            args += ["--limit", str(limit)]
        return await self.run(*args) + self._note()

    async def findings(
        self,
        file: str | None = None,
        unit: str | None = None,
        rule: str | None = None,
        include_core: bool = False,
        limit: int | None = None,
        wait: bool = True,
    ) -> str:
        self._check()
        await self._freshness()
        waited = ""
        if wait:
            t0 = time.time()
            if await self.wait_for_rebuild():
                waited = f"(Waited {time.time() - t0:.0f}s for the dependency index to pick up your changes.)\n\n"
        args = ["findings"]
        for flag, v in (("--file", file), ("--unit", unit), ("--rule", rule)):
            if v:
                args += [flag, v]
        if limit is not None:
            args += ["--limit", str(limit)]
        # --cust works on every ifsdep-ai version; --all needs 0.5.5 or later. Older versions
        # reject it as an unknown argument, and they show Core findings without a flag anyway.
        text = await self.run(*args, "--all" if include_core else "--cust")
        if include_core and "unknown argument: --all" in text:
            text = await self.run(*args)
        return waited + text + self._note()

    async def bad_overrides(self, path: str) -> str:
        """Every @Override/@Overtake in one .plsql/.plsvc with no base method, as a short report
        (empty when there are none). The generator stops at the first one; this lists them all."""
        self._check()
        await self._freshness()
        await self.wait_for_rebuild()
        text = await self.run("findings", "--file", Path(path).as_posix(), "--rule", "OVERRIDE_NO_BASE", "--limit", "100")
        bad = []
        for block in re.split(r"\n\s*\n", text):
            if not block.startswith(("WARNING OVERRIDE_NO_BASE", "ERROR OVERRIDE_NO_BASE")):
                continue
            title = block.splitlines()[0].split("OVERRIDE_NO_BASE", 1)[1].strip()
            line = re.search(r"^\s*at .*:(\d+)\s*$", block, re.M)
            bad.append((int(line.group(1)) if line else 0, f"- line {line.group(1)}: {title}" if line else f"- {title}"))
        if not bad:
            return ""
        bad = [b for _, b in sorted(bad)]
        return (
            f"The dependency map found {len(bad)} @Override/@Overtake method(s) in {Path(path).name} "
            "with no base method in the indexed Core and Cust code. The generator stops at the first one, "
            "so fix them all: check each name and parameter list against the base package "
            "(`unit <Package>_API` lists its methods), or drop the annotation if it's a new method.\n"
            + "\n".join(bad)
        )

    async def status(self) -> str:
        self._check()
        await self._freshness()
        return await self.run("status") + self._note()

    async def close(self) -> None:
        task = self.rebuild_task
        if task and not task.done():
            task.cancel()
