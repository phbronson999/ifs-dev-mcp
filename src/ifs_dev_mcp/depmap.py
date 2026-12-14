"""Run `ifsdep-ai` (from ifs-dependency-map) queries against its prebuilt index."""

from __future__ import annotations

import asyncio
from pathlib import Path

from .config import Settings

QUERY_COMMANDS = ("find", "callers", "callees", "impact", "unit", "trace")


class DepmapError(RuntimeError):
    pass


class Depmap:
    def __init__(self, settings: Settings):
        self.s = settings

    def _check(self) -> None:
        if not self.s.ifsdep_ai or not Path(self.s.ifsdep_ai).is_file():
            raise DepmapError(f"ifsdep-ai not found: {self.s.ifsdep_ai or '(not set)'}")
        if not self.s.ifsdep_index or not Path(self.s.ifsdep_index).is_file():
            raise DepmapError(
                f"index not found: {self.s.ifsdep_index or '(not set)'}. "
                "The user builds it with `ifsdep-ai init --core <core> --cust <workspace>`."
            )

    async def run(self, *args: str, timeout: float = 120) -> str:
        self._check()
        proc = await asyncio.create_subprocess_exec(
            self.s.ifsdep_ai, *args, "--index", self.s.ifsdep_index,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise DepmapError(f"ifsdep-ai {' '.join(args)} timed out after {timeout:.0f}s") from None
        text = out.decode("utf-8", errors="replace")
        if proc.returncode:
            text += "\n" + err.decode("utf-8", errors="replace")
        return text.strip() or "(no output)"

    async def query(self, command: str, name: str, depth: int | None = None, limit: int | None = None) -> str:
        if command not in QUERY_COMMANDS:
            raise DepmapError(f"unknown command {command!r}")
        args = [command, name]
        if depth is not None:
            args += ["--depth", str(depth)]
        if limit is not None:
            args += ["--limit", str(limit)]
        return await self.run(*args)

    async def findings(
        self,
        file: str | None = None,
        unit: str | None = None,
        rule: str | None = None,
        cust_only: bool = False,
        limit: int | None = None,
    ) -> str:
        args = ["findings"]
        for flag, v in (("--file", file), ("--unit", unit), ("--rule", rule)):
            if v:
                args += [flag, v]
        if cust_only:
            args.append("--cust")
        if limit is not None:
            args += ["--limit", str(limit)]
        return await self.run(*args)

    async def status(self) -> str:
        return await self.run("status")
