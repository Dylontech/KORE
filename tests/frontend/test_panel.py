import base64
import gzip
import json
import os
import re
import runpy
import shutil
import struct
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread

import pytest

# Claude Code is never run: only its result is there.
FINISHED_TASK = """
import sys
from pathlib import Path
from kore import delegate
delegate.executable = lambda: "/usr/bin/false"
project = Path(sys.argv[1])
project.mkdir()
task = delegate.AgentTask(path=project, branch="", base="", goal="Escribir un guion", criteria="x")
number = task.save()
(delegate.begin(number, task) / "guion.md").write_text("uno\\ndos\\n")
delegate.finish(number, "done", "Listo.")
"""


def run_panel(directory, check_file, env):
    root = Path(__file__).resolve().parents[2]
    panel = directory / "panel"
    shutil.copytree(root / "ui/quickshell", panel)
    shell = panel / "shell.qml"
    # Exercise the real controls without exposing test-only IPC on the desktop.
    checks = Path(__file__).with_name(check_file).read_text()
    shell.write_text("import QtTest as QtTest\n" + shell.read_text().rstrip().removesuffix("}") + checks + "\n}")
    result = subprocess.run(["qs", "-p", str(shell)], env=env, timeout=90,
                            capture_output=True, text=True, check=False)
    logs = result.stdout + result.stderr
    assert "PANEL_OK" in logs and result.returncode == 0, logs
    assert "TypeError" not in logs and "ReferenceError" not in logs, logs


def test_avatar_layers_share_one_grid():
    source = (Path(__file__).resolve().parents[2] / "ui/quickshell/KoreArt.js").read_text()
    columns, lines = (int(re.search(rf"var {name} = (\d+)", source)[1]) for name in ("columns", "lines"))
    layers = re.findall(r"^ {8}\w+: \[\n(.*?)^ {8}\],", source, re.DOTALL | re.MULTILINE)
    assert len(layers) >= 9
    for layer in layers:
        rows = [json.loads(row.strip().rstrip(",")) for row in layer.splitlines()]
        assert len(rows) == lines and {len(row) for row in rows} == {columns}


def test_the_finishes_of_the_room_have_their_textures():
    folder = Path(__file__).resolve().parents[2] / "ui/quickshell"
    finishes = set(re.findall(r'Finish \{ id: \w+; name: "(\w+)"', (folder / "Room.qml").read_text()))
    assert finishes == {"wood", "floor", "wall", "cloth"}
    assert {path.name for path in (folder / "room").iterdir()} == {
        f"{name}_{image}" for name in finishes for image in ("color.jpg", "normal.png", "detail.jpg")}


def test_the_converter_keeps_the_shading_of_the_model():
    convert = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/avatar3d.py"))["toon_materials"]

    def material(name, **toon):
        return {"name": name, "pbrMetallicRoughness": {}, "alphaMode": "MASK", "emissiveFactor": [1, 1, 1],
                "extensions": {"VRMC_materials_mtoon": {"outlineWidthFactor": 0.001, **toon}}}

    result = convert({"materials": [
        material("Hair_HAIR", outlineWidthMode="none"), material("Coat", outlineWidthMode="worldCoordinates"),
        material("Iris_00_EYE"), {"name": "Plain", "pbrMetallicRoughness": {}}]})
    assert set(result) == {"Hair_HAIR", "Coat"}  # The eyes stay without shadows.
    assert result["Hair_HAIR"]["outline"] == 0 and result["Coat"]["outline"] == 0.001
    assert result["Hair_HAIR"]["shine"] == [1, 1, 1] and result["Coat"]["cutoff"] == 0.5


def test_the_converter_reads_the_clothes_of_the_viewer(tmp_path):
    convert = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/avatar3d.py"))
    gltf = {"materials": [{"name": "Shoe"}, {"name": "Shoe"}, {"name": "Sole"}],
            "nodes": [{"name": "Body"}, {"name": "Outfit_school"}, {"name": "Outfit_sun"}, {}]}
    text, rest = json.dumps(gltf).encode(), b"binary chunk"
    text += b" " * (-len(text) % 4)
    model = (b"glTF" + struct.pack("<II", 2, 20 + len(text) + len(rest)) + struct.pack("<I", len(text)) + b"JSON" + text + rest)
    page = (b'<button data-o="sun">Sun &amp; Sea</button><script id="vrm" type="text/plain">'
            + base64.b64encode(gzip.compress(model)) + b'</script><script>a={school:{},sun:{hold:"left"}}</script>')
    viewer = tmp_path / "viewer.html"
    viewer.write_bytes(page)
    assert convert["read_model"](viewer) == model  # Compressed or not.
    unique = convert["with_unique_materials"](model)
    assert struct.unpack("<I", unique[8:12])[0] == len(unique) and unique.endswith(rest)
    result = convert["read_gltf"](unique)
    assert len({material["name"] for material in result["materials"]}) == 3
    assert convert["outfits"](result, page) == [{"id": "school", "name": "School", "hold": ""},
                                                {"id": "sun", "name": "Sun & Sea", "hold": "L"}]


@pytest.mark.skipif(not shutil.which("node"), reason="Node no instalado")
def test_hair_swings_and_settles():
    source = (Path(__file__).resolve().parents[2] / "ui/quickshell/HairPhysics.js").read_text()
    check = """
const half = Math.PI / 12, scene = {position: [0, 0, 0], rotation: [0, 0, 0, 1]}
const joint = node => ({node, position: [0, -0.1, 0], rotation: [0, 0, 0, 1], tail: [0, -0.1, 0],
                        stiffness: 0.8, drag: 0.4, gravity: [0, 0, 0], radius: 0.01})
const spheres = [{node: "ball", offset: [0, 0, 0], radius: 0}]
const hair = create([{parent: "head", joints: [joint("a"), joint("b")]}], spheres, () => scene)
const run = () => { let bend = 0; step(hair, 1 / 30, (_, q) => { bend = Math.max(bend, 1 - Math.abs(q[3])) }); return bend }
const still = run()
scene.rotation = [0, 0, Math.sin(half), Math.cos(half)]
const swing = run()
let end
for (let i = 0; i < 200; i++) end = run()
spheres[0].offset = add(rotate(inverse(scene.rotation), hair.chains[0].joints[1].now), [0.01, 0, 0])
spheres[0].radius = 0.03
run()
const tail = hair.chains[0].joints[1].now, ball = rotate(scene.rotation, spheres[0].offset)
const gap = Math.sqrt(dot(add(tail, scaled(ball, -1)), add(tail, scaled(ball, -1))))
console.log(JSON.stringify({still, swing, end, gap}))
"""
    result = subprocess.run(["node", "-e", source.removeprefix(".pragma library") + check],
                            timeout=20, capture_output=True, text=True, check=True)
    values = json.loads(result.stdout)
    assert values["still"] < 1e-9 and values["end"] < 1e-6  # Rest is stable.
    assert values["swing"] > 1e-4  # The hair arrives after the head.
    assert values["gap"] > 0.02  # A sphere pushes it away.


@pytest.mark.skipif(not shutil.which("node"), reason="Node no instalado")
@pytest.mark.parametrize("columns, rows", [(46, 39), (108, 49), (150, 68), (10, 5)])
def test_the_rain_leaves_a_whole_k(columns, rows):
    source = (Path(__file__).resolve().parents[2] / "ui/quickshell/AsciiRain.js").read_text()
    check = f"""
const rain = create({columns}, {rows}, Math.random), times = [0, 0.4, 0.8, 1.1, formed, 1.9]
console.log(JSON.stringify(times.map(time => frame(rain, time))))
"""
    result = subprocess.run(["node", "-e", source.removeprefix(".pragma library") + check],
                            timeout=20, capture_output=True, text=True, check=True)
    frames = json.loads(result.stdout)
    for frame in frames:
        for layer in frame.values():
            assert len(layer) == rows and {len(row) for row in layer} == {columns}
    cells = [{(x, y) for y, row in enumerate(frame["solid"]) for x, char in enumerate(row) if char != " "} for frame in frames]
    assert not cells[0] and all(before <= after for before, after in pairwise(cells))
    assert cells[-2] == cells[-1] and cells[-1]  # Complete in time.
    if columns < 14:
        return  # Too small for the whole letter, but it does not fail.
    (left, right), (top, bottom) = ((min(axis), max(axis)) for axis in zip(*cells[-1], strict=True))
    assert abs(left - (columns - 1 - right)) <= 1 and abs(top - (rows - 1 - bottom)) <= 1
    size = (bottom - top + 1) // 7
    assert ["".join("#" if (left + 2 * size * x, top + size * y) in cells[-1] else "." for x in range(7)) for y in range(7)] == [
        "##...##", "##..##.", "##.##..", "####...", "##.##..", "##..##.", "##...##"]


@pytest.mark.skipif(not shutil.which("qs"), reason="Quickshell no instalado")
def test_chat_navigation_and_copy():
    with TemporaryDirectory() as temp:
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="1")
        run_panel(Path(temp), "chat_view_checks.qmlpart", env)


@pytest.fixture
def planner():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/v1/audio/transcriptions":
                requests.append({"body": body, "key": self.headers["Authorization"]})
                response = {"text": "dictado desde el servidor de prueba"}
            else:
                requests.append(json.loads(body))
                response = self.chat_response()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

        def chat_response(self):
            if self.path == "/v1/responses":
                return {"output": [
                    {"type": "web_search_call", "status": "completed"},
                    {"type": "message", "content": [{
                        "type": "output_text", "text": "Respuesta web",
                        "annotations": [{"type": "url_citation", "title": "Arch Linux",
                                         "url": "https://archlinux.org/", "end_index": 13}],
                    }]},
                ]}
            plan = {"action": "create", "path": "panel.txt", "content": "<b>hola</b>"}
            if requests[-1]["messages"][-1]["content"] == "crea un html de un login":
                plan = {"action": "create", "path": "login.html", "content": "<form></form>"}
            if "adiós" in requests[-1]["messages"][-1]["content"]:
                plan["path"] = "otro.txt"
            return {"choices": [{"message": {"content": json.dumps(plan)}}]}

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.skipif(not shutil.which("qs"), reason="Quickshell no instalado")
def test_panel_with_real_bridge(planner):
    endpoint, requests = planner
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        # Real voice worker, synthetic PipeWire and session. Never touch a live mic.
        recorder = directory / "pw-record"
        recorder.write_text(f"#!{sys.executable}\n" + r"""
import os
import time

for i in range(500):
    os.write(1, (b"\x00\x10" if 15 <= i < 45 else b"\x00\x00") * 320)
    time.sleep(0.02)
""")
        recorder.chmod(0o700)
        session = directory / "loginctl"
        session.write_text("#!/bin/sh\necho Active=yes\necho LockedHint=no\n")
        session.chmod(0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp,
                   TEST_STEAM="1" if Path("/usr/share/applications/steam.desktop").is_file() else "0",
                   KORE_FILES_ROOT=temp, TEST_PLANNER_URL=endpoint,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="0",
                   KORE_PROVIDER="fake", NO_PROXY="*", XDG_SESSION_ID="test",
                   KORE_VOICE_MODEL=str(directory / "no-vosk"),
                   KORE_WHATSAPP_BRIDGE=temp, KORE_STT_URL="", KORE_STT_MODEL="", KORE_STT_API_KEY="",
                   PATH=os.pathsep.join([temp, str(Path(sys.executable).parent), os.environ["PATH"]]))
        with subprocess.Popen([sys.executable, "-m", "kore.kored"], env=env) as server:
            try:
                for _ in range(50):
                    if (directory / "kore/kored.sock").is_socket():
                        break
                    try:
                        server.wait(timeout=0.1)
                    except subprocess.TimeoutExpired:
                        continue
                    pytest.fail("No se pudo iniciar el servicio temporal")
                run_panel(directory, "panel_checks.qmlpart", env)
                assert json.loads((directory / "kore/panel.json").read_text()) == {"avatar": "2d", "layout": "wide", "walls": "white", "outfit": "uniforme"}
                audio = requests.pop()
                assert audio["key"] == "Bearer dummy-audio" and b"audio-prueba" in audio["body"]
                assert b"RIFF" in audio["body"] and b"\x00\x10" * 320 in audio["body"]
                assert b"messages" not in audio["body"] and b"history" not in audio["body"]
                assert [r["model"] for r in requests] == ["deepseek-flash", *["large"] * 7]
                for request, query in zip(requests[5:], ["noticias", "Arch Linux", "Linux"], strict=True):
                    assert request["tools"] == [{"type": "web_search"}]
                    assert request["input"][1:] == [{"role": "user", "content": query}]
                assert (directory / "login.html").read_text() == "<form></form>"
                assert (directory / "panel.txt").read_text() == "<b>hola</b>"
            finally:
                server.terminate()
                server.wait(timeout=5)


@pytest.mark.skipif(not shutil.which("qs"), reason="Quickshell no instalado")
def test_voice_panel_without_microphone():
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        bridge = directory / "korectl"
        bridge.write_text(f"#!{sys.executable}\n" + """
import json
import sys
import time

operation = sys.argv[1]
if operation == "voice":
    for line in sys.stdin:
        cmd = json.loads(line)
        phrase = "apruebo cinco tres" if cmd["mode"] == "review" else ""
        print(json.dumps(dict(event="ready", epoch=cmd["epoch"], phrase=phrase)), flush=True)
elif operation == "speak":
    import time
    from pathlib import Path
    data = json.loads(sys.stdin.readline())
    with Path(__file__).with_name("spoken").open("a") as log:
        print(data["text"], data["volume"], file=log)
    print(json.dumps(dict(event="mouth", delay=0, step=0.04, vowels="a" * 400, levels="9" * 400)), flush=True)
    time.sleep(20)
elif operation == "chat":
    data = json.loads(sys.stdin.readline())
    decision = data["decision"]
    reply = dict(ok=True, session_id=data["session_id"], request_id=data["request_id"], reply="fin")
    if not decision:
        kind = "launch" if data["source"] == "text" else "apply"
        reply.update(requires_approval=True, approval_id=kind, approval_kind=kind, approval_scope="prueba")
    else:
        assert data["approval_id"] in {"launch", "apply"}
        reply["reply"] = "cancelada" if decision == "cancel" else "hecho"
        if data["source"] == "voice":
            reply["speak_volume"] = 0.5
    print(json.dumps(reply))
else:
    print(json.dumps(dict(ok=True, api_version=1, provider="fake")))
""")
        bridge.chmod(0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="1",
                   PATH=temp + os.pathsep + os.environ["PATH"])
        run_panel(directory, "voice_checks.qmlpart", env)
        assert (directory / "spoken").read_text() == "cancelada 0.5\nprueba 1\n"


@pytest.mark.skipif(not shutil.which("qs"), reason="Quickshell no instalado")
def test_greeting_at_login():
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        bridge = directory / "korectl"
        bridge.write_text(f"#!{sys.executable}\n" + """
import json, pathlib, sys, time
here = pathlib.Path(__file__).parent
operation = sys.argv[1]
if operation == "speak":
    data = json.loads(sys.stdin.readline())
    with (here / "spoken").open("a") as log:
        print(data["text"], data["volume"], file=log)
    time.sleep(5)
elif operation == "settings":
    with (here / "asked").open("a") as log:
        log.write("x")
    asked = (here / "asked").stat().st_size
    if asked == 1:  # The service is still starting.
        print(json.dumps({"ok": False, "error": {"message": "sin servicio"}}))
    else:
        print(json.dumps({"ok": True, "personality": {"name": "Ana" if asked == 2 else ""},
                          "speech": {"output": {"enabled": asked == 2, "volume": 0.5}}}))
else:
    print(json.dumps({"ok": True, "api_version": 1, "provider": "fake"}))
""")
        bridge.chmod(0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp, USER="usuario",
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="1",
                   PATH=temp + os.pathsep + os.environ["PATH"])
        run_panel(directory, "greeting_checks.qmlpart", env)
        spoken = (directory / "spoken").read_text()
        assert re.fullmatch(r"Buen[oa]s (días|tardes|noches), Ana\. ¿Qué vamos a hacer hoy\? 0\.5\n", spoken)


@pytest.mark.skipif(not shutil.which("qs") or not shutil.which("ffmpeg"), reason="Quickshell o ffmpeg no instalado")
def test_whatsapp_reply_window():
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        for name, *options in (("f.jpg", "-frames:v", "1"), ("s.webp", "-c:v", "libwebp_anim", "-loop", "0")):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:d=0.5:r=4", *options,
                            str(directory / name)], check=True, timeout=20)
        (directory / "korectl").write_text(f"#!{sys.executable}\n" + """
import json, pathlib, sys
here = pathlib.Path(__file__).parent
operation = sys.argv[1]
if operation not in ("whatsapp-chat", "whatsapp-media"):
    print(json.dumps({"ok": True, "api_version": 1, "provider": "fake"})); sys.exit()
request = json.loads(sys.stdin.readline())
if operation == "whatsapp-media":
    kind, name, moves = {"F": ("image", "f.jpg", False), "S": ("sticker", "s.webp", True),
                         "A": ("audio", "a.ogg", False)}[request["message"]]
    print(json.dumps({"ok": True, "media": {"kind": kind, "path": str(here / name), "moves": moves}})); sys.exit()
sent, reason, log = None, "", here / "sent"
if request.get("text") == "falla": sent, reason = False, "No pude confirmar"
elif request.get("text"): sent = True; log.write_text(request["text"])
def item(id, text, kind="", mine=False, at=0):
    return {"id": id, "mine": mine, "time": 1700000000 + at, "text": text, **({"kind": kind, "seconds": 20} if kind else {})}
messages = [item("T", "Hola <b>¿vienes?</b>"), item("F", "[foto] En la playa", "image"), item("S", "[sticker]", "sticker"),
            item("A", "[audio]", "audio"), item("V", "[video]", "video")]
if log.exists(): messages.append(item("M", log.read_text(), mine=True))
print(json.dumps({"ok": True, "sent": sent, "reason": reason, "chat": {
    "name": "Ana", "detail": "número terminado en 2222", "online": True, "messages": messages}}))
""")
        (directory / "pw-play").write_text("#!/bin/sh\nexec sleep 20\n")
        for name in ("korectl", "pw-play"):
            (directory / name).chmod(0o700)
        shot = os.environ.get("TEST_SHOT", str(directory / "shot.png"))
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp, TEST_SHOT=shot,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="0",
                   PATH=os.pathsep.join([temp, os.environ["PATH"]]))
        run_panel(directory, "reply_checks.qmlpart", env)
        assert Path(shot).stat().st_size


@pytest.mark.skipif(not shutil.which("qs"), reason="Quickshell no instalado")
def test_lookups_and_stop_with_real_bridge():
    release = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            last = request["messages"][-1]
            message = {"role": "assistant", "content": "Hola desde la API"}
            if last["content"] == "cuenta algo":
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                for text in ("[emoción: ", "alegría] Había", " una vez", "... fin."):
                    piece = {"choices": [{"delta": {"content": text}}]}
                    self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(0.5)
                return
            if last["content"] == "piensa despacio":
                release.wait(60)
                return
            if "prepara notas" in str(request["messages"]):
                done = sum(m["role"] == "tool" for m in request["messages"])
                steps = [{"action": "mkdir", "path": "notas"}, {"action": "create", "path": "notas/a.txt", "content": "hola"}]
                message = {"role": "assistant", "content": "Notas listas."} if done == 2 else {
                    "role": "assistant", "content": None, "tool_calls": [{"id": f"c{done}", "type": "function", "function": {
                        "name": "cambiar_archivo", "arguments": json.dumps(steps[done])}}]}
            elif last["role"] == "tool":
                message["content"] = "[emoción: duda] Toca pagar la luz." if "luz" in last["content"] else "Sin datos"
            elif "mañana" in last["content"]:
                message = {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "c1", "type": "function", "function": {"name": "consultar_recordatorios", "arguments": "{}"}}]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": message}]}).encode())

    with TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as api:
        Thread(target=api.serve_forever, daemon=True).start()
        directory = Path(temp)
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp, KORE_FILES_ROOT=temp,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="0", NO_PROXY="*",
                   KORE_PROVIDER="gpt", KORE_EXTERNAL_URL=f"http://127.0.0.1:{api.server_port}/v1",
                   KORE_EXTERNAL_MODEL="modelo", KORE_EXTERNAL_API_KEY="dummy", KORE_VOICE_MODEL=str(directory / "no-vosk"),
                   KORE_WHATSAPP_BRIDGE=temp, KORE_STT_URL="", KORE_STT_MODEL="", KORE_STT_API_KEY="",
                   PATH=os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]]))
        (directory / "kore").mkdir(mode=0o700, exist_ok=True)
        (directory / "kore/screen.json").write_text('{"kitty": "Kitty"}')
        subprocess.run([sys.executable, "-c", FINISHED_TASK, str(directory / "Videos")], env=env, check=True)
        with subprocess.Popen([sys.executable, "-m", "kore.kored"], env=env) as server:
            try:
                deadline = time.monotonic() + 10
                while not (directory / "kore/kored.sock").is_socket():
                    assert server.poll() is None and time.monotonic() < deadline, "No se pudo iniciar el servicio temporal"
                    time.sleep(0.05)
                run_panel(directory, "agent_checks.qmlpart", env)
                assert (directory / "Videos/guion.md").read_text() == "uno\ndos\n"
                assert (directory / "notas/a.txt").read_text() == "hola"
                assert json.loads((directory / "kore/screen.json").read_text()) == {}
            finally:
                release.set()
                server.terminate()
                server.wait(timeout=5)
                api.shutdown()


@pytest.mark.skipif(not shutil.which("qs"), reason="Quickshell no instalado")
def test_kore_speaks_while_the_answer_is_written():
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        bridge = directory / "korectl"
        bridge.write_text(f"#!{sys.executable}\n" + """
import json, sys, time
from pathlib import Path
here, operation = Path(__file__).parent, sys.argv[1]
if operation == "speak":
    for line in sys.stdin:
        with (here / "spoken").open("a") as log: log.write(line)
        if json.loads(line).get("end"): break
elif operation == "chat":
    data = json.loads(sys.stdin.readline())
    def say(**event): print(json.dumps(event), flush=True); time.sleep(0.4)
    fails = data["message"] == "falla"
    say(event="start")
    say(event="text", text="Hola. ", speak_volume=0.5)
    say(event="text", text="Adiós.", speak_volume=0.5)
    if fails: print(json.dumps(dict(ok=False, error=dict(message="se cortó"))))
    else: print(json.dumps(dict(ok=True, session_id=data["session_id"], request_id=data["request_id"],
                                reply="Hola. Adiós.", speak_volume=0.5)))
elif operation == "voice":
    for line in sys.stdin: pass
elif operation == "health" and not (here / "started").exists():
    (here / "started").touch()  # The service was not there yet: the panel must notice when it is.
    print(json.dumps(dict(ok=False, error=dict(message="No está en ejecución"))))
else:
    print(json.dumps(dict(ok=True, api_version=1, provider="fake")))
""")
        bridge.chmod(0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="0",
                   PATH=temp + os.pathsep + os.environ["PATH"])
        run_panel(directory, "live_checks.qmlpart", env)
        lines = [json.loads(line) for line in (directory / "spoken").read_text().splitlines()]
        whole = [{"volume": 0.5, "stream": True}, {"text": "Hola. "}, {"text": "Adiós."}]
        assert lines == [*whole, {"end": True}, *whole]  # Not read twice, and silenced when it fails.
