import pytest

from kore import games, notify


@pytest.fixture(autouse=True)
def isolated_user_files(tmp_path_factory, monkeypatch):
    # The developer's own permissions, keys and learned names must not change results.
    home = tmp_path_factory.mktemp("user")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "cache"))
    monkeypatch.setattr(games, "_DIRECTORIES", ())  # Nor their installed games.


@pytest.fixture(autouse=True)
def silent_desktop(monkeypatch):
    # No test may show a notice or play a sound on the developer's desktop.
    async def nothing(*_argv, **_kwargs):
        return None
    monkeypatch.setattr(notify, "_spawn", nothing)
