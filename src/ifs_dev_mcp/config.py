"""Settings, read from a TOML file and overridden by environment variables.

The config file is `$IFS_DEV_MCP_CONFIG`, or `%LOCALAPPDATA%\\ifs-dev-mcp\\config.toml`.
Every key can also be set as an environment variable, `IFS_DEV_MCP_<KEY>` (upper case),
except the `[preferences]` table.
"""

from __future__ import annotations

import glob
import os
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "ifs-dev-mcp"

GEN_MODES = ("shadow", "in-place")


@dataclass
class Settings:
    # IFS code generator (from the IFS Cloud Development Kit VS Code extension). Needs Java 11+.
    java: str = "java"
    java_opts: list[str] = field(default_factory=lambda: ["-Xmx6g"])
    jar: str = ""
    # The Cust workspace (Developer Studio project's `workspace` folder) and the Core checkout.
    cust: str = ""
    core: str = ""
    # The customer's solution set. Generation only sees the Core components it enables, like
    # Developer Studio. Default: <project parent>/customer-baseline/fndbas/solutionset.yaml.
    # Set to "none" to generate against the full Core checkout.
    solution_set: str = ""
    # "in-place": generate into the project's real build/gen, like Developer Studio.
    # "shadow": generate in a mirrored copy of the workspace, leaving build/gen alone (for
    # checking the tool's output against Developer Studio's with compare_with_devstudio).
    gen_mode: str = "in-place"
    shadow_dir: str = str(DATA_DIR / "shadow")
    # ifs-dependency-map
    ifsdep_ai: str = ""
    ifsdep_index: str = ""
    # The documentation vault (or an unzipped "Download as Obsidian vault" folder).
    docs: str = ""
    docs_exclude: list[str] = field(
        default_factory=lambda: [".obsidian", ".claude", ".git", ".trash", "Projects"]
    )
    # The signature in the history lines of scaffolded files. Empty: the placeholder `SIGN`.
    sign: str = ""
    # The user's design preferences, passed on with the matching skills (see preferences.py).
    preferences: dict = field(default_factory=dict)

    # ---- derived paths -------------------------------------------------------------

    @property
    def project_dir(self) -> Path:
        """The folder that holds `workspace` and `build`."""
        return Path(self.cust).parent

    @property
    def gen_workspace(self) -> Path:
        """The workspace the code generator runs against."""
        if self.gen_mode == "shadow":
            return Path(self.shadow_dir) / "workspace"
        return Path(self.cust)

    @property
    def gen_root(self) -> Path:
        """Where generated files land: `<workspace>/../build/gen`."""
        return self.gen_workspace.parent / "build" / "gen"

    @property
    def devstudio_gen_root(self) -> Path:
        """Developer Studio's own output for the real project."""
        return self.project_dir / "build" / "gen"

    def sign_status(self) -> str:
        if self.sign.strip():
            return f"sign: {self.sign.strip()}"
        return "sign: not set (history lines get the placeholder SIGN)"

    def problems(self) -> list[str]:
        out = []
        if self.gen_mode not in GEN_MODES:
            out.append(f"gen_mode must be one of {GEN_MODES}, not {self.gen_mode!r}")
        for key in ("cust", "core", "docs"):
            v = getattr(self, key)
            if not v:
                out.append(f"{key} is not set")
            elif not Path(v).is_dir():
                out.append(f"{key} folder not found: {v}")
        if not (Path(self.java).is_file() or shutil.which(self.java)):
            out.append(
                f"Java not found: {self.java}. The code generator needs Java 11 or later; "
                "install it, and set `java` in the config if it isn't on PATH"
            )
        if not self.jar or not Path(self.jar).is_file():
            out.append(f"code generator JAR not found: {self.jar or '(not set)'}")
        if not self.ifsdep_ai or not Path(self.ifsdep_ai).is_file():
            out.append(f"ifsdep-ai not found: {self.ifsdep_ai or '(not set)'}")
        if not self.ifsdep_index or not Path(self.ifsdep_index).is_file():
            out.append(f"ifsdep-ai index not found: {self.ifsdep_index or '(not set)'}")
        return out


def _default_jar() -> str:
    """Newest ifs-dev-buildtasks.jar in our data folder, then in the VS Code extension's storage."""
    candidates = sorted(glob.glob(str(DATA_DIR / "codegen" / "*" / "ifs-dev-buildtasks.jar")))
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates += sorted(
            glob.glob(
                os.path.join(
                    appdata, "Code", "User", "globalStorage", "ifs.ifsclouddevelopmentkit", "*",
                    "ifs-dev-buildtasks.jar",
                )
            )
        )
    return candidates[-1] if candidates else ""


def _default_java() -> str:
    home = os.environ.get("JAVA_HOME")
    if home and Path(home, "bin", "java.exe").is_file():
        return str(Path(home, "bin", "java.exe"))
    return "java"


def load() -> Settings:
    path = Path(os.environ.get("IFS_DEV_MCP_CONFIG", DATA_DIR / "config.toml"))
    values: dict = {}
    if path.is_file():
        with path.open("rb") as f:
            values = tomllib.load(f)
    s = Settings()
    for name, default in vars(Settings()).items():
        env = os.environ.get(f"IFS_DEV_MCP_{name.upper()}")
        if env is not None and not isinstance(default, dict):
            values[name] = env.split(os.pathsep) if isinstance(default, list) else env
        if name in values:
            setattr(s, name, values[name])
    if not s.jar:
        s.jar = _default_jar()
    if s.java == "java":
        s.java = _default_java()
    if not s.solution_set and s.cust:
        guess = Path(s.cust).parent.parent / "customer-baseline" / "fndbas" / "solutionset.yaml"
        if guess.is_file():
            s.solution_set = str(guess)
    if not s.ifsdep_ai and (DATA_DIR / "bin" / "ifsdep-ai.exe").is_file():
        s.ifsdep_ai = str(DATA_DIR / "bin" / "ifsdep-ai.exe")
    if not s.ifsdep_index and (DATA_DIR / "depmap" / "ifsdep-ai.idx").is_file():
        s.ifsdep_index = str(DATA_DIR / "depmap" / "ifsdep-ai.idx")
    return s
