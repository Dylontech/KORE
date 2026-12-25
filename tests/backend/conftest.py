import pytest


@pytest.fixture(autouse=True)
def isolated_user_files(tmp_path_factory, monkeypatch):
    # The developer's own permissions, keys and learned names must not change results.
    home = tmp_path_factory.mktemp("user")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
