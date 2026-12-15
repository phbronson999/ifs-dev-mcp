"""Extension/generator version report and how a changed generate request is reported."""
import zipfile

import pytest

from ifs_dev_mcp import codegen
from ifs_dev_mcp.codegen import CodegenError, check_result, extension_version, jar_build, version_report


def _jar(tmp_path, build):
    p = tmp_path / "ifs-dev-buildtasks.jar"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("META-INF/MANIFEST.MF", f"Manifest-Version: 1.0\r\nCodegen-Version: {build}\r\n")
    return str(p)


def _home(tmp_path, *versions):
    for v in versions:
        (tmp_path / ".vscode" / "extensions" / f"ifs.ifsclouddevelopmentkit-{v}").mkdir(parents=True)
    return tmp_path


def test_reads_jar_build_and_newest_extension(tmp_path):
    assert jar_build(_jar(tmp_path, "25.1.0.0576.LSP.20260707")) == "25.1.0.0576.LSP.20260707"
    assert jar_build(tmp_path / "missing.jar") is None
    assert extension_version(_home(tmp_path, "0.0.9", "0.0.11", "0.0.10")) == "0.0.11"
    assert extension_version(tmp_path / "nobody") is None


def test_tested_versions_have_no_warning(tmp_path):
    lines = version_report(_jar(tmp_path, codegen.TESTED_CODEGEN), _home(tmp_path, codegen.TESTED_EXTENSION))
    assert lines[0].endswith(f"{codegen.TESTED_EXTENSION} (tested)") and lines[1].endswith("(tested)")
    assert not any(ln.startswith("WARNING") for ln in lines)


def test_other_versions_warn(tmp_path):
    lines = version_report(_jar(tmp_path, "26.1.0.0001.LSP.20270101"), _home(tmp_path, "0.0.12"))
    text = "\n".join(lines)
    assert f"0.0.12 (tested with {codegen.TESTED_EXTENSION})" in text
    assert f"26.1.0.0001.LSP.20270101 (tested with {codegen.TESTED_CODEGEN})" in text
    assert "WARNING" in text and codegen.GENERATE_REQUEST in text


def test_known_result_shapes_pass():
    assert check_result(None) == {}
    assert check_result("Failure: x") == {"status": "Failure: x"}
    ok = {"status": "done", "generatedFiles": ["file:///c:/gen/x.api"]}
    assert check_result(ok) is ok


@pytest.mark.parametrize("res", [["x.api"], {"files": ["x.api"]}, {"status": "", "generatedFiles": "x.api"}])
def test_unknown_result_shape_says_the_request_changed(res):
    with pytest.raises(CodegenError, match="suggests IFS changed it"):
        check_result(res)


def test_unknown_method_is_recognized():
    assert codegen._unknown_method('{"code": -32601, "message": "Unsupported request method: generateCodeWithSecondaryLocation"}')
    assert not codegen._unknown_method('{"code": -32603, "message": "NullPointerException"}')
