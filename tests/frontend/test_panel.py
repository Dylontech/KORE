import json
import os
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import pytest


def run_panel(directory, check_file, env):
    root = Path(__file__).resolve().parents[2]
    panel = directory / "panel"
    shutil.copytree(root / "ui/quickshell", panel)
    shell = panel / "shell.qml"
    # Exercise the real controls without exposing test-only IPC on the desktop.
    checks = Path(__file__).with_name(check_file).read_text()
    shell.write_text("import QtTest as QtTest\n" + shell.read_text().rstrip().removesuffix("}") + checks + "\n}")
    result = subprocess.run(["qs", "-p", str(shell)], env=env, timeout=40,
                            capture_output=True, text=True, check=False)
    logs = result.stdout + result.stderr
    assert "PANEL_OK" in logs and result.returncode == 0, logs
    assert "TypeError" not in logs and "ReferenceError" not in logs, logs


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
                   KORE_VOICE_MODEL=str(directory / "no-vosk"), KORE_STT_FALLBACK="0",
                   KORE_STT_URL="", KORE_STT_MODEL="", KORE_STT_API_KEY="",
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
                audio = requests.pop()
                assert audio["key"] == "Bearer dummy-audio" and b"audio-prueba" in audio["body"]
                assert b"RIFF" in audio["body"] and b"\x00\x10" * 320 in audio["body"]
                assert b"messages" not in audio["body"] and b"history" not in audio["body"]
                assert [r["model"] for r in requests] == ["deepseek-flash", "large", "large", "large", "large"]
                # Exactly the two explicitly approved searches (click and Ctrl+Enter).
                for request, query in zip(requests[3:], ["Arch Linux", "Linux"], strict=True):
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

operation = sys.argv[1]
if operation == "voice":
    for line in sys.stdin:
        cmd = json.loads(line)
        phrase = "apruebo cinco tres" if cmd["mode"] == "review" else ""
        print(json.dumps(dict(event="ready", epoch=cmd["epoch"], phrase=phrase)), flush=True)
elif operation == "chat":
    data = json.loads(sys.stdin.readline())
    decision = data["decision"]
    reply = dict(ok=True, session_id=data["session_id"], request_id=data["request_id"], reply="fin")
    if not decision or decision == "send":
        kind = "apply" if decision else "send"
        reply.update(requires_approval=True, approval_id=kind, approval_kind=kind, approval_scope="prueba")
    else:
        assert decision == "cancel" and data["approval_id"] in {"send", "apply"}
        reply["reply"] = "cancelada"
    print(json.dumps(reply))
else:
    print(json.dumps(dict(ok=True, api_version=1, provider="fake")))
""")
        bridge.chmod(0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="1",
                   PATH=temp + os.pathsep + os.environ["PATH"])
        run_panel(directory, "voice_checks.qmlpart", env)


@pytest.mark.skipif(not shutil.which("qs"), reason="Quickshell no instalado")
def test_voice_correction_uses_only_transcript_and_respects_drafts():
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        bridge = directory / "korectl"
        bridge.write_text(f"#!{sys.executable}\n" + """
import json
import sys

operation = sys.argv[1]
if operation == "health":
    print(json.dumps(dict(ok=True, api_version=1, provider="deepseek", voice_correction=True)))
elif operation == "voice":
    for line in sys.stdin:
        cmd = json.loads(line)
        print(json.dumps(dict(event="ready", epoch=cmd["epoch"], phrase="")), flush=True)
elif operation == "voice-correct":
    data = json.loads(sys.stdin.readline())
    assert set(data) == {"request_id", "text"}
    if data["text"] == "abre es tim, clone hero y chrome":
        print(json.dumps(dict(ok=True, request_id=data["request_id"],
                              text="abre Steam, Clone Hero y Chrome")), flush=True)
    else:
        print(json.dumps(dict(ok=False, error=dict(message="API no disponible"))), flush=True)
else:
    print(json.dumps(dict(ok=False, error=dict(message="unexpected operation"))))
""")
        bridge.chmod(0o700)
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_START_HIDDEN="1",
                   PATH=temp + os.pathsep + os.environ["PATH"])
        run_panel(directory, "voice_correction_checks.qmlpart", env)
