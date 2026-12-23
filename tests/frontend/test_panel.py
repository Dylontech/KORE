from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

import pytest


@pytest.fixture
def planner():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            plan = {"action": "create", "path": "panel.txt", "content": "<b>hola</b>"}
            if requests[-1]["messages"][-1]["content"] == "crea un html de un login":
                plan = {"action": "create", "path": "login.html", "content": "<form></form>"}
            response = {"choices": [{"message": {"content": json.dumps(plan)}}]}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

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
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        panel = directory / "panel"
        shutil.copytree(root / "ui/quickshell", panel)
        shell = panel / "shell.qml"
        # Exercise the real controls without exposing test-only IPC on the desktop.
        checks = Path(__file__).with_name("panel_checks.qmlpart").read_text()
        shell.write_text(shell.read_text().rstrip().removesuffix("}") + checks + "\n}")
        env = dict(os.environ, XDG_RUNTIME_DIR=temp, XDG_CONFIG_HOME=temp,
                   KORE_FILES_ROOT=temp, TEST_PLANNER_URL=endpoint,
                   QT_QPA_PLATFORM="offscreen", KORE_UI_MOCK="0", KORE_PROVIDER="fake", NO_PROXY="*",
                   PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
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
                result = subprocess.run(["qs", "-p", str(shell)], env=env, timeout=25,
                                        capture_output=True, text=True)
                logs = result.stdout + result.stderr
                assert "PANEL_OK" in logs and result.returncode == 0, logs
                assert "TypeError" not in logs and "ReferenceError" not in logs, logs
                assert [r["model"] for r in requests] == ["deepseek-flash", "large", "large"]
                assert (directory / "login.html").read_text() == "<form></form>"
                assert (directory / "panel.txt").read_text() == "<b>hola</b>"
            finally:
                server.terminate()
                server.wait(timeout=5)
