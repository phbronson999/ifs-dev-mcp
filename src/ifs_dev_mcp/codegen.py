"""Drive IFS's code generator (`ifs-dev-buildtasks.jar -lsp`) without VS Code.

The JAR ships with the IFS Cloud Development Kit VS Code extension and is under the IFS
Development License: it is used from the user's own install and never bundled here.

What the server gives us (checked against the 25R1-GA generator, build 25.1.0.0576):
- `textDocument/publishDiagnostics` for opened files. These are **syntax** errors only.
- `generateCodeWithSecondaryLocation [fileUri, corePath]` (a private, undocumented request)
  writes the same files Developer Studio does into `<workspace>/../build/gen` and returns
  `{status, generatedFiles}`. The status text is the generator log; `ERROR :` lines in it
  report **semantic** problems such as a missing referenced model file.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from .config import DATA_DIR, Settings
from .coreview import core_view
from .modelcheck import entity_problems

GENERATE_REQUEST = "generateCodeWithSecondaryLocation"
# What generation was tested with. The request above is private to the IFS Cloud Development
# Kit extension (beta), so a newer extension or generator may change it without notice.
TESTED_EXTENSION = "0.0.11"
TESTED_CODEGEN = "25.1.0.0576.LSP.20260707"
EXTENSION_ID = "ifs.ifsclouddevelopmentkit"
SEVERITY = {1: "error", 2: "warning", 3: "info", 4: "hint"}
# generate merges these without checking PL/SQL bodies, so syntax-check them first.
PRECHECK_SUFFIXES = {".plsql", ".plsvc", ".views", ".storage"}
SKIP_DIRS = {".git", ".vscode", ".idea", "node_modules"}


def to_uri(p: str | Path) -> str:
    """The URI shape VS Code sends: file:///c%3A/Users/..."""
    s = str(Path(p).resolve()).replace("\\", "/")
    s = s[0].lower() + s[1:]
    return "file:///" + quote(s, safe="/")


def from_uri(u: str) -> Path:
    if not u.startswith("file:"):
        return Path(u)
    p = unquote(urlparse(u).path)
    if re.match(r"^/[A-Za-z]:", p):
        p = p[1:]
    return Path(p)


class CodegenError(RuntimeError):
    pass


def jar_build(jar: str | Path) -> str | None:
    """The generator build from the JAR's manifest (`Codegen-Version`), e.g. 25.1.0.0576.LSP.20260707."""
    try:
        with zipfile.ZipFile(jar) as z:
            manifest = z.read("META-INF/MANIFEST.MF").decode("utf-8", errors="replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    m = re.search(r"^Codegen-Version:\s*(\S+)", manifest, re.M)
    return m.group(1) if m else None


def _version_key(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.-]", v))


def extension_version(home: Path | None = None) -> str | None:
    """The newest installed IFS Cloud Development Kit extension in VS Code, or None."""
    root = (home or Path.home()) / ".vscode" / "extensions"
    found = [d.name[len(EXTENSION_ID) + 1:] for d in root.glob(f"{EXTENSION_ID}-*") if d.is_dir()]
    return max(found, key=_version_key) if found else None


def version_report(jar: str, home: Path | None = None) -> list[str]:
    """Status lines: installed extension and generator build against the tested ones."""
    ext, build = extension_version(home), jar_build(jar) if jar else None
    lines = [
        f"IFS Cloud Development Kit extension: {ext or 'not found in VS Code'}"
        + (" (tested)" if ext == TESTED_EXTENSION else f" (tested with {TESTED_EXTENSION})" if ext else ""),
        f"code generator build: {build or 'unknown'}"
        + (" (tested)" if build == TESTED_CODEGEN else f" (tested with {TESTED_CODEGEN})"),
    ]
    if (ext and ext != TESTED_EXTENSION) or build != TESTED_CODEGEN:
        lines.append(
            f"WARNING: generation uses {GENERATE_REQUEST}, a private request of the extension's code "
            "generator, and these versions differ from the tested ones. If generate fails or returns "
            "nothing, a changed request is the likely cause: report it on ifs-dev-mcp."
        )
    return lines


def request_changed(detail: str, jar: str = "") -> CodegenError:
    build = jar_build(jar) if jar else None
    return CodegenError(
        f"The code generator's {GENERATE_REQUEST} request failed in a way that suggests IFS changed it "
        f"({detail}). This server was tested with extension {TESTED_EXTENSION} and generator build "
        f"{TESTED_CODEGEN}; installed: extension {extension_version() or 'not found'}, generator build "
        f"{build or 'unknown'}. Generate in Developer Studio meanwhile, and report this on ifs-dev-mcp."
    )


def check_result(res, jar: str = "") -> dict:
    """The generate request's result as {status, generatedFiles}; a shape we don't know means it changed."""
    if res is None:
        return {}
    if isinstance(res, str):
        return {"status": res}
    if not isinstance(res, dict) or not ({"status", "error", "generatedFiles"} & res.keys()):
        raise request_changed(f"unexpected result: {str(res)[:200]}", jar)
    files = res.get("generatedFiles")
    if files is not None and not (isinstance(files, list) and all(isinstance(f, str) for f in files)):
        raise request_changed(f"generatedFiles is not a list of paths: {str(files)[:200]}", jar)
    return res


def _unknown_method(err: str) -> bool:
    return "-32601" in err or bool(re.search(r"unsupported request method|unhandled method|method not found", err, re.I))


def _strip_task(line: str) -> str:
    return re.sub(r"^\s*\[\w+\]\s*", "", line).strip()


def _no_output_hint(src: Path) -> str:
    """Why a successful run can produce no files."""
    try:
        head = src.read_text(encoding="utf-8", errors="replace")[:200]
    except OSError:
        head = ""
    if head.lstrip().upper().startswith("OBSOLETE FILE"):
        return "Nothing generated: the file is marked OBSOLETE FILE."
    unit = src.stem.split("-")[0]
    if src.suffix == ".fragment":
        return (
            "Nothing generated: a fragment's code is generated into the projection and client that "
            f"include it. Find them with callers('{unit}') and generate those."
        )
    if src.suffix == ".plsvc":
        return (
            "Nothing generated: a .plsvc is merged into its projection's (or fragment's) generated "
            f"-Base.plsvc. Generate {unit}-Cust.projection, or the projection that includes fragment {unit}."
        )
    return "Nothing generated and no errors reported. Run again with log_lines=40 to see the generator log."


# ---------------------------------------------------------------------------------------
# Workspace tracking: which files changed since the generator last saw them
# ---------------------------------------------------------------------------------------


def _scan(root: Path) -> dict[str, tuple[int, int]]:
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            full = os.path.join(dirpath, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            out[os.path.relpath(full, root)] = (st.st_size, st.st_mtime_ns)
    return out


class WorkspaceTracker:
    """Keeps the generator's view of the workspace current.

    In shadow mode it also mirrors the real workspace into the shadow copy, copying only
    files that changed.
    """

    def __init__(self, source: Path, target: Path | None):
        self.source = source
        self.target = target  # None = in place
        self.snapshot: dict[str, tuple[int, int]] | None = None

    def sync(self) -> list[tuple[Path, int]]:
        """Bring the target up to date. Returns (path in generator workspace, LSP change type)."""
        current = _scan(self.source)
        first = self.snapshot is None
        if first and self.target is None:
            # In place, first look: nothing to report, the generator reads the disk itself.
            self.snapshot = current
            return []
        if first:
            # Shadow, first look: compare with what is already in the shadow copy.
            previous = _scan(self.target) if self.target.exists() else {}
        else:
            previous = self.snapshot
        changes: list[tuple[Path, int]] = []
        gen_ws = self.target or self.source
        for rel, sig in current.items():
            old = previous.get(rel)
            if old == sig:
                continue
            if self.target is not None:
                dst = self.target / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.source / rel, dst)  # copy2 keeps mtime, so the next scan matches
            changes.append((gen_ws / rel, 1 if old is None else 2))
        for rel in previous.keys() - current.keys():
            if self.target is not None:
                try:
                    (self.target / rel).unlink()
                except FileNotFoundError:
                    pass
            changes.append((gen_ws / rel, 3))
        self.snapshot = current
        return changes

    def map_path(self, path: Path) -> Path:
        """A real-workspace path to the generator workspace."""
        path = path.resolve()
        try:
            rel = path.relative_to(self.source.resolve())
        except ValueError as e:
            raise CodegenError(f"{path} is not inside the Cust workspace {self.source}") from e
        return (self.target or self.source) / rel


# ---------------------------------------------------------------------------------------
# LSP client
# ---------------------------------------------------------------------------------------


class LspClient:
    def __init__(self, settings: Settings, workspace: Path, core: Path):
        self.s = settings
        self.workspace = workspace
        self.core = core
        self.proc: asyncio.subprocess.Process | None = None
        self.next_id = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.diagnostics: dict[str, list] = {}
        self.diag_events: dict[str, asyncio.Event] = {}
        self.server_info: dict = {}
        self.stderr_tail: list[str] = []
        self.tasks: list[asyncio.Task] = []

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self) -> None:
        jar = Path(self.s.jar)
        self.proc = await asyncio.create_subprocess_exec(
            self.s.java, *self.s.java_opts, "-jar", str(jar), "-lsp",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(jar.parent),
            limit=64 * 1024 * 1024,
        )
        self.tasks = [asyncio.create_task(self._reader()), asyncio.create_task(self._stderr())]
        folders = [
            {"uri": to_uri(self.workspace), "name": "workspace"},
            {"uri": to_uri(self.core), "name": "Core Files"},
        ]
        self.folders = folders
        init = await self.request(
            "initialize",
            {
                "processId": os.getpid(),
                "rootUri": to_uri(self.workspace),
                "workspaceFolders": folders,
                "capabilities": {
                    "workspace": {
                        "configuration": True,
                        "workspaceFolders": True,
                        "didChangeWatchedFiles": {"dynamicRegistration": False},
                    },
                    "textDocument": {"publishDiagnostics": {"relatedInformation": True}},
                },
            },
            timeout=300,
        )
        self.server_info = init or {}
        await self.notify("initialized", {})

    async def stop(self) -> None:
        if not self.alive:
            return
        try:
            await self.request("shutdown", None, timeout=15)
            await self.notify("exit", None)
            await asyncio.wait_for(self.proc.wait(), 10)
        except Exception:  # noqa: BLE001 - best effort
            pass
        if self.alive:
            self.proc.kill()
        for t in self.tasks:
            t.cancel()

    async def _send(self, msg: dict) -> None:
        if not self.alive:
            raise CodegenError("code generator is not running" + self._stderr_hint())
        body = json.dumps(msg).encode()
        self.proc.stdin.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        await self.proc.stdin.drain()

    async def request(self, method: str, params, timeout: float):
        self.next_id += 1
        rid = self.next_id
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        await self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(rid, None)

    async def notify(self, method: str, params) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _stderr_hint(self) -> str:
        return ("\n" + "".join(self.stderr_tail[-15:])) if self.stderr_tail else ""

    async def _stderr(self) -> None:
        while True:
            line = await self.proc.stderr.readline()
            if not line:
                return
            self.stderr_tail = (self.stderr_tail + [line.decode(errors="replace")])[-50:]

    async def _reader(self) -> None:
        r = self.proc.stdout
        try:
            while True:
                headers = {}
                while True:
                    line = await r.readline()
                    if not line:
                        raise EOFError
                    line = line.decode().strip()
                    if not line:
                        break
                    k, _, v = line.partition(":")
                    headers[k.lower()] = v.strip()
                body = await r.readexactly(int(headers["content-length"]))
                await self._handle(json.loads(body))
        except (EOFError, asyncio.IncompleteReadError):
            err = CodegenError("code generator exited" + self._stderr_hint())
            for fut in self.pending.values():
                if not fut.done():
                    fut.set_exception(err)

    async def _handle(self, msg: dict) -> None:
        if "id" in msg and "method" not in msg:
            fut = self.pending.get(msg["id"])
            if fut and not fut.done():
                if "error" in msg:
                    fut.set_exception(CodegenError(json.dumps(msg["error"])))
                else:
                    fut.set_result(msg.get("result"))
            return
        method = msg.get("method")
        params = msg.get("params") or {}
        if "id" in msg:  # server -> client request
            result = None
            if method == "workspace/configuration":
                result = [None for _ in params.get("items", [])]
            elif method == "workspace/workspaceFolders":
                result = self.folders
            await self._send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
            return
        if method == "textDocument/publishDiagnostics":
            uri = params["uri"]
            self.diagnostics[uri] = params["diagnostics"]
            ev = self.diag_events.get(uri)
            if ev:
                ev.set()


# ---------------------------------------------------------------------------------------
# High-level operations
# ---------------------------------------------------------------------------------------


def _rel_or_abs(p: Path, root: Path) -> str:
    try:
        return str(p.resolve().relative_to(root.resolve())).replace("\\", "/")
    except ValueError:
        return str(p)


class Codegen:
    def __init__(self, settings: Settings):
        self.s = settings
        shadow = Path(settings.shadow_dir) / "workspace" if settings.gen_mode == "shadow" else None
        self.tracker = WorkspaceTracker(Path(settings.cust), shadow)
        self.client: LspClient | None = None
        self.lock = asyncio.Lock()
        self.core: Path | None = None  # Core folder the generator sees
        self.excluded: list[str] = []  # components the solution set leaves out
        self.outputs_file = DATA_DIR / f"outputs-{settings.gen_mode}.json"
        try:
            self.outputs: dict[str, list[str]] = json.loads(self.outputs_file.read_text("utf-8"))
        except (OSError, ValueError):
            self.outputs = {}

    # -- lifecycle --

    async def _ensure(self) -> LspClient:
        problems = [p for p in self.s.problems() if not p.startswith(("ifsdep", "docs"))]
        if problems:
            raise CodegenError("code generator not configured: " + "; ".join(problems))
        changes = await asyncio.to_thread(self.tracker.sync)
        if self.core is None:
            ss = self.s.solution_set
            if ss and ss.lower() != "none":
                self.core, self.excluded = await asyncio.to_thread(core_view, Path(self.s.core), Path(ss))
            else:
                self.core = Path(self.s.core)
        if self.client is None or not self.client.alive:
            self.client = LspClient(self.s, self.s.gen_workspace, self.core)
            await self.client.start()
        elif changes:
            await self.client.notify(
                "workspace/didChangeWatchedFiles",
                {"changes": [{"uri": to_uri(p), "type": t} for p, t in changes]},
            )
        return self.client

    async def close(self) -> None:
        if self.client:
            await self.client.stop()

    async def version(self) -> dict:
        async with self.lock:
            c = await self._ensure()
            cmds = (c.server_info.get("capabilities") or {}).get("executeCommandProvider", {})
            out = {"commands": cmds.get("commands", []), "core": str(self.core), "excluded": self.excluded}
            for key, cmd in (("version", "ifs/getVersion"), ("target", "ifs/getTargetVersion")):
                try:
                    out[key] = await c.request("workspace/executeCommand", {"command": cmd, "arguments": []}, 30)
                except Exception as e:  # noqa: BLE001
                    out[key] = f"unavailable ({e})"
            return out

    # -- validate --

    async def _diagnostics(self, c: LspClient, real: Path, timeout: float) -> list[dict] | None:
        """Open the file in the LSP server and return its diagnostics (None on timeout)."""
        uri = to_uri(self.tracker.map_path(real))
        ev = asyncio.Event()
        c.diag_events[uri] = ev
        c.diagnostics.pop(uri, None)
        await c.notify(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": uri,
                    "languageId": real.suffix.lstrip("."),
                    "version": int(time.time()),
                    "text": real.read_text(encoding="utf-8", errors="replace"),
                }
            },
        )
        try:
            await asyncio.wait_for(ev.wait(), timeout)
            return c.diagnostics.get(uri, [])
        except asyncio.TimeoutError:
            return None
        finally:
            c.diag_events.pop(uri, None)
            # Close again so generation reads the file from disk, not from memory.
            await c.notify("textDocument/didClose", {"textDocument": {"uri": uri}})

    @staticmethod
    def _diag_line(real: Path, d: dict) -> str:
        start = d["range"]["start"]
        sev = SEVERITY.get(d.get("severity", 1), "error")
        return f"{real}:{start['line'] + 1}:{start['character'] + 1}: {sev}: {d['message']}"

    async def _precheck(self, real: Path, timeout: float = 60) -> list[str]:
        """Syntax errors that generation would silently merge (PL/SQL bodies aren't checked by generate)."""
        if real.suffix.lower() not in PRECHECK_SUFFIXES:
            return []
        diags = await self._diagnostics(await self._ensure(), real, timeout)
        # The parser can report the same error twice.
        return list(dict.fromkeys(self._diag_line(real, d) for d in diags or [] if d.get("severity", 1) == 1))

    async def validate(self, paths: list[str], timeout: float = 60) -> str:
        async with self.lock:
            c = await self._ensure()
            lines = []
            for p in paths:
                real = Path(p)
                if not real.is_file():
                    lines.append(f"{p}: file not found")
                    continue
                diags = await self._diagnostics(c, real, timeout)
                if diags is None:
                    lines.append(f"{real}: no diagnostics within {timeout:.0f}s (file type may not be checked)")
                elif not diags:
                    lines.append(f"{real}: no syntax errors")
                lines += list(dict.fromkeys(self._diag_line(real, d) for d in diags or []))
                if real.suffix.lower() == ".entity":
                    text = real.read_text("utf-8", errors="replace")
                    lines += [f"{real}:{ln}:{col}: error: {msg}" for ln, col, msg in entity_problems(text)]
            lines.append(
                "(Diagnostics cover syntax, plus key attributes marked public in .entity files, which "
                "generate cleanly but fail to compile on deploy. Run generate to catch semantic problems "
                "such as unknown references.)"
            )
            return "\n".join(lines)

    # -- generate --

    def _predict_outputs(self, gen_path: Path) -> list[Path]:
        """Files the generator is likely to (re)write for this source, so we can diff them."""
        key = str(gen_path)
        if key in self.outputs:
            return [Path(p) for p in self.outputs[key]]
        stem = gen_path.stem  # UserPrinter-Cust
        base = stem.split("-")[0]  # UserPrinter
        root = self.s.gen_root
        if not root.exists():
            return []
        out = []
        for dirpath, _, filenames in os.walk(root):
            for name in filenames:
                rest = name[len(base):] if name.startswith(base) else None
                if (rest is not None and (rest[:1] in ("-", ".") or rest.startswith("Entity"))) or name == (
                    f"translationDb_{stem}.xml"
                ):
                    out.append(Path(dirpath) / name)
        return out

    async def _generate(self, path: str, timeout: float = 900) -> dict:
        real = Path(path)
        if not real.is_file():
            raise CodegenError(f"file not found: {path}")
        c = await self._ensure()
        gen_path = self.tracker.map_path(real)
        t0 = time.time()
        syntax = await self._precheck(real)
        if syntax:
            return {
                "files": [], "errors": syntax, "warnings": [], "status": "", "seconds": time.time() - t0,
                "source": real, "blocked": True,
            }
        try:
            res = await c.request(GENERATE_REQUEST, [to_uri(gen_path), str(self.core)], timeout=timeout)
        except CodegenError as e:
            if _unknown_method(str(e)):
                raise request_changed(f"the generator doesn't know the request: {e}", self.s.jar) from e
            raise
        secs = time.time() - t0
        res = check_result(res, self.s.jar)
        status = str(res.get("status") or res.get("error") or "")
        files = [from_uri(f) if isinstance(f, str) else Path(str(f)) for f in res.get("generatedFiles") or []]
        files = [f if f.is_absolute() else self.s.gen_root / f for f in files]
        # Log lines look like "[generateDatabaseFiles] ERROR : Cannot find model file ..."
        errors = [_strip_task(ln) for ln in status.splitlines() if re.search(r"\bERROR\s*:", ln)]
        warnings = [_strip_task(ln) for ln in status.splitlines() if re.search(r"\bWARN(ING)?\s*:", ln)]
        if not errors and status.startswith("Failure"):
            errors = [status.splitlines()[0]]
        # The generator writes next to the real folder of the file it generates. Anything
        # outside build/gen means the workspace isn't laid out as expected: report it loudly.
        root = os.path.normcase(os.path.realpath(self.s.gen_root))
        stray = [f for f in files if not os.path.normcase(os.path.realpath(f)).startswith(root)]
        if stray:
            errors.append(
                f"the generator wrote outside {self.s.gen_root} (check these files): "
                + ", ".join(str(f) for f in stray[:5])
            )
        if self.tracker.target is not None:  # show the agent its own workspace paths
            shadow_ws, real_ws = str(self.tracker.target), str(self.tracker.source)
            errors = [e.replace(shadow_ws, real_ws) for e in errors]
            warnings = [w.replace(shadow_ws, real_ws) for w in warnings]
        if files:
            self.outputs[str(gen_path)] = [str(f) for f in files]
            try:
                self.outputs_file.parent.mkdir(parents=True, exist_ok=True)
                self.outputs_file.write_text(json.dumps(self.outputs, indent=1), "utf-8")
            except OSError:
                pass
        return {
            "files": files, "errors": errors, "warnings": warnings, "status": status, "seconds": secs,
            "source": real,
        }

    def _format(self, r: dict, log_lines: int = 0) -> str:
        root = self.s.gen_root
        if r.get("blocked"):
            return "\n".join(
                [
                    "Not generated: the syntax check found errors. The generator would merge this code "
                    "without checking it, so fix these first (lines can point a little past the real mistake, "
                    "at the end of the method):",
                    *[f"  {e}" for e in r["errors"]],
                ]
            )
        out = [f"Generated {len(r['files'])} file(s) in {r['seconds']:.1f}s into {root} ({self.s.gen_mode} mode)"]
        for f in r["files"]:
            size = f.stat().st_size if f.exists() else 0
            out.append(f"  {_rel_or_abs(f, root)}  ({size:,} bytes)")
        if r["errors"]:
            out.append("Errors:")
            out += [f"  {e}" for e in r["errors"]]
        if r["warnings"]:
            out.append("Warnings:")
            out += [f"  {w}" for w in r["warnings"][:30]]
        if not r["files"] and not r["errors"]:
            out.append(_no_output_hint(r["source"]))
        if log_lines:
            out += ["Generator log (tail):"] + [f"  {ln}" for ln in r["status"].splitlines()[-log_lines:]]
        return "\n".join(out)

    async def generate(self, path: str, log_lines: int = 0) -> str:
        async with self.lock:
            return self._format(await self._generate(path), log_lines)

    async def generate_diff(self, path: str, context: int = 3, max_lines: int = 600) -> str:
        async with self.lock:
            await self._ensure()
            gen_path = self.tracker.map_path(Path(path))
            before = {}
            for f in self._predict_outputs(gen_path):
                try:
                    before[f.resolve()] = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
            r = await self._generate(path)
            out = [self._format(r)]
            if r.get("blocked"):
                return out[0]
            root = self.s.gen_root
            diff_lines: list[str] = []
            for f in r["files"]:
                new = f.read_text(encoding="utf-8", errors="replace") if f.exists() else ""
                old = before.get(f.resolve())
                name = _rel_or_abs(f, root)
                if old is None:
                    diff_lines.append(f"--- {name}: new file (or no earlier copy), {len(new.splitlines())} lines")
                    continue
                d = list(
                    difflib.unified_diff(
                        old.splitlines(), new.splitlines(), f"a/{name}", f"b/{name}", n=context, lineterm=""
                    )
                )
                if d:
                    diff_lines += d
            if not diff_lines:
                out.append("No changes in the generated files compared with before this run.")
            else:
                out.append("")
                if len(diff_lines) > max_lines:
                    extra = len(diff_lines) - max_lines
                    diff_lines = diff_lines[:max_lines] + [f"... {extra} more diff lines (raise max_lines)"]
                out += diff_lines
            return "\n".join(out)

    def compare_with_devstudio(self, max_lines: int = 300, path: str | None = None) -> str:
        """Shadow mode: compare our generated files with Developer Studio's build/gen."""
        if self.s.gen_mode != "shadow":
            return "Only meaningful in shadow mode: in-place mode writes to Developer Studio's build/gen."
        ours_root, ds_root = self.s.gen_root, self.s.devstudio_gen_root
        if path:
            files = [Path(p) for p in self.outputs.get(str(self.tracker.map_path(Path(path))), [])]
            if not files:
                return f"Run generate on {path} first."
        else:
            files = [Path(p) for ps in self.outputs.values() for p in ps]
        out, same = [], 0
        built_by = re.compile(r"^--\s+Built by:")
        for f in files:
            rel = _rel_or_abs(f, ours_root)
            ds = ds_root / rel
            if not ds.exists():
                out.append(f"only in shadow: {rel}")
                continue
            a = [ln for ln in ds.read_text("utf-8", errors="replace").splitlines() if not built_by.match(ln)]
            b = [ln for ln in f.read_text("utf-8", errors="replace").splitlines() if not built_by.match(ln)]
            d = list(difflib.unified_diff(a, b, f"devstudio/{rel}", f"shadow/{rel}", n=2, lineterm=""))
            if d:
                out += d
            else:
                same += 1
        head = f"{same} of {len(files)} file(s) match Developer Studio's output (ignoring the 'Built by' line)."
        if len(out) > max_lines:
            out = out[:max_lines] + [f"... {len(out) - max_lines} more lines"]
        return "\n".join([head, *out])
