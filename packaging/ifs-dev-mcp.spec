# PyInstaller spec for the standalone ifs-dev-mcp.exe: one file, its own Python, the
# prompt templates included. Build from the repo root:
#   .venv\Scripts\pip install -e .[build]
#   .venv\Scripts\pyinstaller packaging\ifs-dev-mcp.spec --noconfirm
# The exe is written to dist\ifs-dev-mcp.exe. Nothing from IFS (the code generator JAR,
# the extension's files) goes in it.

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

root = Path(SPECPATH).parent
prompts = root / "src" / "ifs_dev_mcp" / "prompts"

a = Analysis(
    [str(root / "packaging" / "entry.py")],
    pathex=[str(root / "src")],
    datas=[(str(p), "ifs_dev_mcp/prompts") for p in prompts.glob("*.md")],
    # The MCP SDK imports some of its parts lazily. Its CLI (`mcp dev`) needs typer and isn't used.
    hiddenimports=collect_submodules("mcp", filter=lambda m: not m.startswith("mcp.cli")) + collect_submodules("ifs_dev_mcp"),
    excludes=["tkinter", "pytest", "mcp.cli", "typer"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ifs-dev-mcp",
    console=True,
    upx=False,
)
