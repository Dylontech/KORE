import json
import os
import subprocess
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from kore import activity, apps, games
from kore.api import create_app
from kore.catalog import AppError
from kore.providers import FakeProvider
from tests.backend.test_activity import manifest

COVER = "0123456789abcdef0123456789abcdef"


@pytest.fixture
def runs(monkeypatch):
    commands = []
    for module in (activity, apps, games):
        monkeypatch.setattr(module, "run_detached", lambda command, env: commands.append(command))
        monkeypatch.setattr(module, "launch_environment", lambda session=None: {})
    monkeypatch.setattr(activity, "session", dict)
    return commands


def epic(folder, *records, category="games", main=None):
    base = Path(os.environ["XDG_DATA_HOME"]) / "com.epicgames.eglv2"
    (base / "cache/prod").mkdir(parents=True)
    lines = [{"version": 1, "entries": 1}]
    for number, extra in records:
        lines.append({"installationId": number, "namespace": "ns", "itemId": "item", "artifactId": number,
                      "dir": str(folder), **extra})
    (base / "installations.jsonl").write_text("\n".join([*map(json.dumps, lines), "{roto"]))
    (base / "cache/prod/catalog-cache.json").write_text(json.dumps({"items": {"item": {"item": {
        "title": "Ciudad", "categories": [{"path": category}], "mainGameItem": main,
        "keyImages": [{"type": "DieselGameBoxTall", "md5": COVER}]}}}}))


def launcher(folder, name, categories):
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName={name}\nExec={name}\nCategories={categories}\n")


def test_steam_games_without_its_tools():
    steam = activity.steam_folder()
    manifest(steam / "steamapps", 10, "Alice", 300)
    manifest(steam / "steamapps", 11, "Zeta # 1", 0)
    manifest(steam / "steamapps", 12, "Borrado", 900, state=2)
    for number, name in ((13, "Proton Experimental"), (14, "Proton 9.0 (Beta)"), (15, "Steam Linux Runtime 4.0"),
                         (228980, "Steamworks Common Redistributables"), (1486350, "VRoid Studio")):
        manifest(steam / "steamapps", number, name, 5)
    for path in ("10/library_600x900.jpg", "11/a#b/library_600x900.jpg"):
        picture = steam / "appcache/librarycache" / path
        picture.parent.mkdir(parents=True)
        picture.touch()
    found = [title.public() for title in games.installed()]
    assert [(item["id"], item["name"], item["store"]) for item in found] == [
        ("steam:10", "Alice", "Steam"), ("steam:11", "Zeta # 1", "Steam")]
    assert found[0]["cover"].endswith("/10/library_600x900.jpg") and "a%23b" in found[1]["cover"]


def test_epic_uses_the_last_state_of_each_installation(tmp_path, runs):
    done = {"complete": True, "version": "1"}
    epic(tmp_path, ("a", {"pendingVersion": "1"}), ("a", done), ("b", done), ("b", {"deleted": True}),
         ("c", {"pendingVersion": "1"}), ("d", {**done, "dir": str(tmp_path / "no")}), ("e --x", done),
         ("f", {"complete": False, "version": "1", "pendingVersion": "2"}))
    images = Path(os.environ["XDG_CACHE_HOME"]) / "com.epicgames.eglv2/images"
    images.mkdir(parents=True)
    (images / f"{COVER}.jpg").touch()
    found = games.installed()
    assert [(title.id, title.name) for title in found] == [("epic:a", "Ciudad"), ("epic:f", "Ciudad")]
    assert found[0].cover == images / f"{COVER}.jpg"
    games.play("epic:a")
    assert runs == [("/usr/bin/EpicGamesLauncher", "com.epicgames.launcher://apps/ns:item:a?action=launch")]


@pytest.mark.parametrize("options", [{"category": "engines"}, {"main": {"id": "x"}}])
def test_epic_content_that_is_not_a_game(tmp_path, options):
    epic(tmp_path, ("a", {"version": "1"}), **options)
    assert games.installed() == []


def test_epic_without_its_catalog_uses_the_folder_name(tmp_path):
    epic(tmp_path, ("a", {"version": "1"}))
    (activity.data_folder() / "com.epicgames.eglv2/cache/prod/catalog-cache.json").write_text("[]")
    assert [title.name for title in games.installed()] == [tmp_path.name]


def test_system_games_without_stores_or_emulators(tmp_path, monkeypatch, runs):
    folder = tmp_path / "applications"
    for name, categories in (("clonehero", "Game;"), ("pokemmo", "Game;AdventureGame;Emulator;"), ("rpcs3", "Game;Emulator;"),
                             ("heroic", "Game;"), ("steam", "Network;FileTransfer;Game;"), ("midi", "Game;Music;"),
                             ("kate", "Utility;")):
        launcher(folder, name, categories)
    monkeypatch.setattr(games, "_DIRECTORIES", (folder,))
    assert [title.id for title in games.installed()] == ["app:clonehero", "app:pokemmo"]
    games.play("app:pokemmo")
    assert runs == [("/usr/bin/gio", "launch", str(folder / "pokemmo.desktop"))]


async def test_the_panel_only_opens_installed_games(runs, monkeypatch):
    manifest(activity.steam_folder() / "steamapps", 10, "Alice", 300)
    async with AsyncClient(transport=ASGITransport(create_app(FakeProvider())), base_url="http://test") as client:
        opened = await client.post("/v1/room", json={"play": "steam:10"})
        assert opened.status_code == 200 and [game["name"] for game in opened.json()["games"]] == ["Alice"]
        assert runs == [("/usr/bin/steam", "steam://rungameid/10")]
        for wanted in ("steam:99", "app:sh", "", "/bin/sh"):
            refused = await client.post("/v1/room", json={"play": wanted})
            assert refused.status_code == 409 and "instalado" in refused.json()["error"]["message"]
        assert len(runs) == 1

        def fail(*_):
            raise subprocess.CalledProcessError(1, "steam")
        monkeypatch.setattr(activity, "run_detached", fail)
        assert "Alice" in (await client.post("/v1/room", json={"play": "steam:10"})).json()["error"]["message"]


def test_an_unknown_game_is_an_error():
    with pytest.raises(AppError):
        games.play("steam:1")
