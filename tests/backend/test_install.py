import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.fixture
def kore(tmp_path):
    """A copy with a pretend environment, home and systemctl. Nothing real is touched."""
    class Kore:
        root, home, log = tmp_path / "copia de kore", tmp_path / "home", tmp_path / "log"
        unit = home / ".config/systemd/user/kored.service"
        panel = home / ".config/quickshell/kore"
        launcher = home / ".local/bin/kore-panel"

        def run(self, name, *options):
            env = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "HOME": str(self.home),
                   "XDG_RUNTIME_DIR": str(tmp_path)}
            return subprocess.run(["bash", str(self.root / name), *options], env=env, capture_output=True,
                                  text=True, check=False)

        def files(self):
            return sorted(p for p in self.home.rglob("*") if p.is_symlink() or p.is_file())

    (Kore.root / "ui/quickshell").mkdir(parents=True)
    Kore.home.mkdir()
    Kore.log.touch()
    for name in ("install.sh", "uninstall.sh"):
        shutil.copy(ROOT / name, Kore.root)
    for name in ("systemctl", "qs"):
        script(tmp_path / "bin" / name, f'echo "{name} $*" >> "{Kore.log}"')
    script(Kore.root / ".venv/bin/python", f'echo "python $*" >> "{Kore.log}"')
    script(Kore.root / ".venv/bin/korectl", "exit 0")
    return Kore()


def test_the_bridge_of_chrome(kore):
    shutil.copytree(ROOT / "integrations/chrome", kore.root / "integrations/chrome")
    result = kore.run("install.sh", "--chrome")
    assert result.returncode == 0 and "Cargar descomprimida" in result.stdout, result.stderr
    bridge = kore.home / ".config/google-chrome/NativeMessagingHosts/com.kore.browser.json"
    data = json.loads(bridge.read_text())
    assert os.access(data["path"], os.X_OK) and Path(data["path"]).is_relative_to(kore.root)
    key = base64.b64decode(json.loads((ROOT / "integrations/chrome/extension/manifest.json").read_text())["key"])
    identity = "".join(chr(ord("a") + int(digit, 16)) for digit in hashlib.sha256(key).hexdigest()[:32])
    assert data["allowed_origins"] == [f"chrome-extension://{identity}/"]
    assert kore.run("uninstall.sh").returncode == 0 and not bridge.exists()


def test_the_extension_of_vscode(kore, tmp_path):
    shutil.copytree(ROOT / "integrations/vscode", kore.root / "integrations/vscode")
    script(tmp_path / "bin/code", f'echo "code $*" >> "{kore.log}"')
    result = kore.run("install.sh", "--vscode")
    assert result.returncode == 0, result.stderr
    assert "code --install-extension" in kore.log.read_text() and "pack.py" in kore.log.read_text()
    assert kore.run("uninstall.sh").returncode == 0 and "--uninstall-extension" not in kore.log.read_text()
    (kore.home / ".vscode/extensions/kore.kore-0.1.0").mkdir(parents=True)
    assert kore.run("uninstall.sh").returncode == 0
    assert "code --uninstall-extension kore.kore" in kore.log.read_text()


def test_the_package_of_the_extension_is_complete(tmp_path):
    target, folder = tmp_path / "kore.vsix", ROOT / "integrations/vscode/extension"
    subprocess.run([sys.executable, str(folder.parent / "pack.py"), str(target)], check=True)
    with ZipFile(target) as file:
        names = {name.removeprefix("extension/") for name in file.namelist() if name.startswith("extension/")}
        assert names == {path.name for path in folder.iterdir()}
        assert 'Id="kore" Version="0.1.0" Publisher="kore"' in file.read("extension.vsixmanifest").decode()


def test_install_twice_and_uninstall(kore):
    for _ in range(2):
        result = kore.run("install.sh")
        assert result.returncode == 0, result.stderr
    assert kore.files() == sorted([kore.unit, kore.panel, kore.launcher])
    assert f'ExecStart="{kore.root}/.venv/bin/kored"' in kore.unit.read_text()
    assert kore.panel.resolve() == kore.root / "ui/quickshell"
    assert "systemctl --user enable kored.service" in kore.log.read_text()

    data = kore.home / ".local/share/kore/chats.sqlite3"
    data.parent.mkdir(parents=True)
    data.touch()
    assert kore.run("uninstall.sh").returncode == 0
    assert kore.files() == [data]
    assert "systemctl --user disable --now kored.service" in kore.log.read_text()
    assert (kore.root / ".venv").is_dir()


def test_the_launcher_starts_the_real_panel(kore, tmp_path):
    kore.run("install.sh")
    script(tmp_path / "bin/qs", f'echo "$KORE_UI_MOCK $(command -v korectl) $*" >> "{kore.log}"; [ "$1" != ipc ]')
    subprocess.run([str(kore.launcher)], env={"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"}, check=True)
    assert kore.log.read_text().splitlines()[-1] == f"0 {kore.root}/.venv/bin/korectl --no-duplicate --config kore"


def test_the_launcher_greets_at_login(kore, tmp_path):
    kore.run("install.sh")
    script(tmp_path / "bin/qs", f'echo "$KORE_UI_MOCK $(command -v korectl) $*" >> "{kore.log}"')
    subprocess.run([str(kore.launcher), "--greet"], env={"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin"}, check=True)
    start = f"0 {kore.root}/.venv/bin/korectl"
    assert kore.log.read_text().splitlines()[-2:] == [
        f"{start} --no-duplicate --daemonize --config kore", f"{start} ipc --config kore call kore greet"]


def test_files_of_the_user_come_back(kore):
    for path in (kore.unit, kore.launcher):
        path.parent.mkdir(parents=True)
        path.write_text("mine\n")
    for _ in range(2):
        assert kore.run("install.sh").returncode == 0
    assert "mine" not in kore.unit.read_text()
    assert kore.run("uninstall.sh").returncode == 0
    assert kore.files() == sorted([kore.unit, kore.launcher])
    assert kore.unit.read_text() == kore.launcher.read_text() == "mine\n"


def test_uninstall_keeps_what_it_did_not_install(kore, tmp_path):
    kore.unit.parent.mkdir(parents=True)
    kore.unit.write_text("mine\n")
    kore.panel.parent.mkdir(parents=True)
    kore.panel.symlink_to(tmp_path)
    assert kore.run("uninstall.sh").returncode == 0
    assert kore.files() == sorted([kore.unit, kore.panel])
    assert kore.log.read_text() == ""


def test_another_panel_stops_the_install_before_any_change(kore):
    kore.panel.mkdir(parents=True)
    assert kore.run("install.sh").returncode == 1
    assert kore.files() == []
    assert kore.log.read_text() == ""


def test_a_failed_environment_leaves_the_session_alone(kore):
    script(kore.root / ".venv/bin/python", "exit 1")
    assert kore.run("install.sh").returncode != 0
    assert kore.files() == []


def test_unknown_option(kore):
    assert kore.run("install.sh", "--nope").returncode == 2
