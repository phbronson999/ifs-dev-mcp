"""The command line: --version, --status, bad arguments, and the version kept in one place."""
import subprocess
import sys
import tomllib
from pathlib import Path

from ifs_dev_mcp import __version__
from ifs_dev_mcp.config import Settings

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "ifs_dev_mcp", *args], capture_output=True, text=True, timeout=120)


def test_version_matches_pyproject():
    with (ROOT / "pyproject.toml").open("rb") as f:
        assert tomllib.load(f)["project"]["version"] == __version__


def test_version_flag():
    r = run("--version")
    assert r.returncode == 0
    assert r.stdout.strip() == f"ifs-dev-mcp {__version__}"


def test_unknown_arguments_show_usage():
    r = run("--bogus")
    assert r.returncode == 2
    assert "unknown arguments: --bogus" in r.stderr
    assert "--status" in r.stderr


def test_missing_java_is_a_problem(tmp_path):
    s = Settings(java=str(tmp_path / "no-java.exe"))
    assert any(p.startswith("Java not found") for p in s.problems())
    s = Settings(java=sys.executable)  # any existing file will do
    assert not any(p.startswith("Java not found") for p in s.problems())
