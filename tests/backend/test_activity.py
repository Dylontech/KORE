import json
import os
import subprocess
from pathlib import Path

import pytest

from kore import activity
from kore.catalog import AppError


def manifest(folder, number, name, played, state=4):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"appmanifest_{number}.acf").write_text(
        f'"AppState"\n{{\n\t"appid"\t\t"{number}"\n\t"name"\t\t"{name}"\n\t"StateFlags"\t\t"{state}"\n'
        f'\t"LastPlayed"\t\t"{played}"\n\t"UserConfig"\n\t{{\n\t\t"name"\t\t"otro"\n\t}}\n}}\n')


def test_recent_games_come_from_every_library(tmp_path):
    steam, other = Path(os.environ["XDG_DATA_HOME"]) / "Steam/steamapps", tmp_path / "disco"
    manifest(steam, 10, "Alice", 300)
    manifest(steam, 11, "Proton Experimental", 0)
    manifest(steam, 12, "Desinstalado", 900, state=2)
    manifest(steam, 431960, "Wallpaper Engine", 999)
    manifest(other / "steamapps", 13, "Bayonetta", 400)
    (steam / "libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n"0"\n{{\n\t"path"\t\t"{other}"\n}}\n}}\n')
    assert [game.name for game in activity.recent_games()] == ["Bayonetta", "Alice"]


def workspace(name, uri, moment):
    folder = Path(os.environ["XDG_CONFIG_HOME"]) / "Code/User/workspaceStorage" / name
    folder.mkdir(parents=True)
    (folder / "workspace.json").write_text(json.dumps({"folder": uri}))
    (folder / "state.vscdb").touch()
    os.utime(folder / "state.vscdb", (moment, moment))


def test_projects_and_window_titles(tmp_path):
    for name in ("KORE", "mi app - dos"):
        (tmp_path / name).mkdir()
    workspace("a", (tmp_path / "KORE").as_uri(), 100)
    workspace("b", (tmp_path / "mi app - dos").as_uri(), 200)
    workspace("c", (tmp_path / "borrado").as_uri(), 300)
    workspace("d", "vscode-remote://ssh/home/x", 400)
    projects = activity.recent_projects()
    assert [project.name for project in projects] == ["mi app - dos", "KORE"]
    assert activity.project_of("● api.py - KORE - Visual Studio Code", projects).name == "KORE"
    assert activity.project_of("KORE - Visual Studio Code", projects).name == "KORE"
    assert activity.project_of("Welcome - Visual Studio Code", projects) is None


def test_only_validated_targets_are_opened(tmp_path, monkeypatch):
    runs = []
    monkeypatch.setattr(activity, "run_detached", lambda command, env: runs.append(command))
    monkeypatch.setattr(activity, "launch_environment", lambda session: {})
    activity.Game("10", "Alice", 1).open({})
    activity.Project(tmp_path).open({}, reuse=True)
    assert runs == [("/usr/bin/steam", "steam://rungameid/10"), ("/usr/bin/code", "--reuse-window", str(tmp_path))]
    for target in (activity.Game("10 --x", "x", 1), activity.Project(tmp_path / "no")):
        with pytest.raises(AppError):
            target.open({})


def test_git_state_does_not_run_repository_hooks(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=x", "-c", "user.email=x@example.com", *args],
                       check=True, capture_output=True)

    assert activity.git_state(tmp_path) is None
    git("init", "-b", "main")
    assert activity.git_state(tmp_path).summary() == ""
    git("config", "core.fsmonitor", f"touch {tmp_path}/ejecutado; false")
    (tmp_path / "a").write_text("1")
    assert activity.git_state(tmp_path).summary() == "1 archivo sin commit"
    assert not (tmp_path / "ejecutado").exists()
    git("-c", "core.fsmonitor=false", "add", "a")
    git("-c", "core.fsmonitor=false", "commit", "-m", "x")
    git("branch", "base")
    git("branch", "--set-upstream-to=base")
    git("-c", "core.fsmonitor=false", "commit", "--allow-empty", "-m", "y")
    assert activity.git_state(tmp_path).summary() == "1 commit sin subir"
