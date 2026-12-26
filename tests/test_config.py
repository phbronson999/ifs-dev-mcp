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


def test_isolated_env_keeps_the_settings_but_not_preferences_or_sign(tmp_path, monkeypatch, request):
    cfg = tmp_path / "user.toml"
    cfg.write_text("cust = 'C:\\x y\\workspace'\nsign = 'JoDoe'\ndocs_exclude = ['.git', \"it's\"]\n\n"
                   "[preferences]\nvalue_lists = \"lookups\"\ncdb = \"per_entity\"\n", encoding="utf-8")
    monkeypatch.setenv("IFS_DEV_MCP_CONFIG", str(cfg))
    monkeypatch.delenv("IFS_DEV_MCP_SIGN", raising=False)
    assert config.load().preferences and config.load().sign == "JoDoe"
    env = request.getfixturevalue("isolated_env")
    for k in ("IFS_DEV_MCP_CONFIG", "IFS_DEV_MCP_SIGN"):
        monkeypatch.setenv(k, env[k])
    s = config.load()
    assert s.preferences == {} and s.sign == ""
    assert s.cust == "C:\\x y\\workspace" and s.docs_exclude == [".git", "it's"]
