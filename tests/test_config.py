"""Settings from the config file and environment variables."""
from ifs_dev_mcp import config


def test_sign_from_config_file_and_environment(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    cfg.write_text("sign = 'JoDoe'\n", encoding="utf-8")
    monkeypatch.setenv("IFS_DEV_MCP_CONFIG", str(cfg))
    monkeypatch.delenv("IFS_DEV_MCP_SIGN", raising=False)
    s = config.load()
    assert s.sign == "JoDoe"
    assert s.sign_status() == "sign: JoDoe"
    monkeypatch.setenv("IFS_DEV_MCP_SIGN", "AnOth")
    assert config.load().sign == "AnOth"


def test_sign_unset_is_reported():
    s = config.Settings()
    assert s.sign == ""
    assert "not set" in s.sign_status() and "SIGN" in s.sign_status()
