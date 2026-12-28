import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
END4 = ROOT / "integrations/end4"


def run(script, root):
    env = dict(os.environ, XDG_CACHE_HOME=str(root / "cache"))  # Never the real notification history.
    return subprocess.run(["bash", str(END4 / script), "--end4-root", str(root)], env=env, capture_output=True, text=True, check=False)


@pytest.fixture
def popup(tmp_path):
    path = tmp_path / "modules/ii/notificationPopup/NotificationPopup.qml"
    path.parent.mkdir(parents=True)
    path.write_text("// original\n")
    return path


def test_install_twice_and_uninstall(tmp_path, popup):
    for _ in range(2):
        assert run("install-dock.sh", tmp_path).returncode == 0
    assert "Kore notification dock" in popup.read_text()
    assert f'"{ROOT}/2D/Emojis"' in (popup.parent / "emojis.js").read_text()
    assert run("uninstall-dock.sh", tmp_path).returncode == 0
    assert [path.name for path in popup.parent.iterdir()] == [popup.name]
    assert popup.read_text() == "// original\n"


def test_an_end4_update_is_never_replaced_by_an_old_copy(tmp_path, popup):
    run("install-dock.sh", tmp_path)
    popup.write_text("// updated\n")
    run("install-dock.sh", tmp_path)
    run("uninstall-dock.sh", tmp_path)
    assert popup.read_text() == "// updated\n"

    run("install-dock.sh", tmp_path)
    popup.write_text("// newer\n")
    assert run("uninstall-dock.sh", tmp_path).returncode == 0
    assert popup.read_text() == "// newer\n"


def test_keeps_the_fullest_history(tmp_path, popup):
    history = tmp_path / "cache/quickshell/notifications/notifications.json"
    history.parent.mkdir(parents=True)
    history.write_text("[1, 2, 3]")
    run("install-dock.sh", tmp_path)
    history.write_text("[4]")  # What a reload of end-4 may leave.
    run("uninstall-dock.sh", tmp_path)
    assert history.with_name(history.name + ".kore-backup").read_text() == "[1, 2, 3]"


def test_refuses_what_is_not_end4(tmp_path):
    assert run("install-dock.sh", tmp_path).returncode == 1
    assert run("uninstall-dock.sh", tmp_path).returncode == 1
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(not shutil.which("node"), reason="Node no instalado")
def test_emoji_rules():
    cases = [
        ("Kore", "Alarma", True, "13_asustada.png"),
        ("Kore", "Recordatorio pendiente", False, "06_piensalo.png"),
        ("Kore", "Alarma te mandó 3 mensajes", False, "10_feliz.png"),
        ("Kore", "WhatsApp desconectado", False, "11_llorando.png"),
        ("Kore", "No envié tu WhatsApp", False, "11_llorando.png"),
        ("Kore", "2 correos nuevos", False, "01_nerd.png"),
        ("Google Chrome", "Correo nuevo", False, "14_pensando.png"),
        ("Gestión de redes", "Sin conexión de red", False, "12_enojada.png"),
        ("Shell", "Batería críticamente baja", True, "07_pc_en_llamas.png"),
        ("Shell", "Batería llena", False, "14_pensando.png"),
        ("Otra", "Algo grave", True, "13_asustada.png"),
    ]
    script = (END4 / "notification-dock/emojis.js").read_text()
    script += f"\nconsole.log(JSON.stringify({json.dumps(cases)}.map(c => fileFor(c[0], c[1], c[2]))))"
    result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [case[3] for case in cases]
