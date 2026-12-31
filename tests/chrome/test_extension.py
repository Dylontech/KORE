"""The extension in a real browser with its own profile, driven like the service does. Set KORE_TEST_CHROME to choose the browser."""
import json
import os
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

import pytest

from kore import pages
from kore.catalog import AppError

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "integrations/chrome"
CHROME = os.getenv("KORE_TEST_CHROME") or next(
    (str(path) for path in sorted(Path.home().glob(".cache/puppeteer/chrome/*/chrome-linux64/chrome"), reverse=True)), "")
pytestmark = pytest.mark.skipif(not CHROME, reason="Chrome para pruebas no instalado")

HOME = """<title>Inicio</title><body style="height:4000px">
<button onclick="log('comprar')">Comprar ahora</button><button onclick="log('sesion')">Iniciar sesión</button>
<button style="display:none" onclick="log('oculto')">Botón oculto</button><button disabled>Desactivado</button>
<a href="/video">Ver película</a><div role="button" aria-label="Menú" onclick="log('menu')">≡</div>
<main><h3><a href="/uno">Primer artículo</a></h3><h3><a href="/dos">Segundo artículo</a></h3></main>
<form action="/buscar"><input type="password" name="clave"><input name="q" placeholder="Buscar"></form>
<iframe srcdoc="<button onclick='parent.log(&quot;marco&quot;)'>Dentro del marco</button>"></iframe>
<script>function log(x) { fetch('/log?x=' + x) }
addEventListener('scroll', () => { clearTimeout(window.t); window.t = setTimeout(() => log('y' + (scrollY > 100)), 100) })</script>"""
VIDEO = """<title>Película</title><video muted style="width:600px;height:300px"></video><script>
const v = document.querySelector('video'), c = document.createElement('canvas'); c.getContext('2d'); v.srcObject = c.captureStream(5)
for (const e of ['play', 'pause']) v.addEventListener(e, () => fetch('/log?x=' + e)); v.play()</script>"""


class Site(BaseHTTPRequestHandler):
    seen: ClassVar[list[str]] = []

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/log":
            self.seen.append(parse_qs(url.query)["x"][0])
        elif url.path != "/favicon.ico":
            self.seen.append(self.path)
        body = {"/": HOME, "/video": VIDEO}.get(url.path, f"<title>Página {url.path[1:]}</title>").encode()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def until(check, limit=8):
    end = time.monotonic() + limit
    while not (found := check()):
        assert time.monotonic() < end, f"No ocurrió a tiempo. Visto: {Site.seen}"
        time.sleep(0.05)
    return found


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    place = tmp_path_factory.mktemp("c")
    runtime, profile = place / "run", place / "profile"
    runtime.mkdir(mode=0o700)
    (profile / "NativeMessagingHosts").mkdir(parents=True)
    host = place / "host"
    host.write_text(f'#!/bin/sh\nPYTHONPATH="{ROOT / "src"}" exec "{sys.executable}" -m kore.browser_host\n')
    host.chmod(0o755)
    (profile / "NativeMessagingHosts/com.kore.browser.json").write_text(json.dumps({
        "name": "com.kore.browser", "description": "Kore", "type": "stdio", "path": str(host),
        "allowed_origins": [f"chrome-extension://{(FOLDER / 'extension-id').read_text().strip()}/"]}))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    before = os.environ.get("XDG_RUNTIME_DIR")
    os.environ["XDG_RUNTIME_DIR"] = str(runtime)
    process = subprocess.Popen([CHROME, "--headless=new", f"--user-data-dir={profile}", "--no-first-run", "--disable-gpu",
                                "--no-default-browser-check", f"--load-extension={FOLDER / 'extension'}", f"{url}/"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until(pages._accounts, 15)
        until(lambda: "/" in Site.seen)
        yield url
        process.terminate()
        process.wait(timeout=10)
        until(lambda: not list(pages.folder().glob("*.sock")))  # Nothing is left behind.
    finally:
        process.kill()
        server.shutdown()
        if before is not None:
            os.environ["XDG_RUNTIME_DIR"] = before
        shutil.rmtree(profile, ignore_errors=True)


def order(message):
    return pages.parse(message).prepare()


def test_a_page_and_its_tabs(chrome):
    seen = Site.seen
    until(lambda: _ready("haz clic en iniciar sesion"))
    assert order("haz clic en iniciar sesión").apply() == "Pulsé «Iniciar sesión»."
    until(lambda: "sesion" in seen)
    buy = order("pulsa el botón comprar")
    assert buy.serious and buy.label == "Comprar ahora" and "comprar" not in seen  # Only found.
    order("pulsa menú").apply()
    until(lambda: "menu" in seen)
    order("haz clic en dentro del marco").apply()
    until(lambda: "marco" in seen)
    for hidden in ("botón oculto", "desactivado", "algo que no está"):
        with pytest.raises(AppError, match="No encontré eso"):
            order(f"pulsa {hidden}")
    order("baja en la página").apply()
    until(lambda: "ytrue" in seen)
    order("ve al inicio de la página").apply()
    until(lambda: seen[-1] == "yfalse")

    order("busca Canción & más en esta página").apply()  # Never in the password.
    until(lambda: any(path.startswith("/buscar?clave=&q=Canci%C3%B3n+%26+m%C3%A1s") for path in seen))
    until(lambda: _ready("vuelve atrás"))
    order("vuelve atrás").apply()
    until(lambda: _ready("abre el segundo resultado"))
    second = order("abre el segundo resultado")
    assert second.label == "Segundo artículo"
    second.apply()
    until(lambda: "/dos" in seen)
    with pytest.raises(AppError, match="cambió"):
        buy.apply()  # That page is no longer there.
    assert "comprar" not in seen

    order("abre una pestaña nueva").apply()
    until(lambda: _ready("ve a la pestaña de dos"))
    assert order("ve a la pestaña de dos").apply() == "Aquí está «Página dos»."
    order("silencia la pestaña").apply()
    order("cierra la pestaña de dos").apply()
    with pytest.raises(AppError, match="esa pestaña"):
        order("ve a la pestaña de dos")
    order("reabre la última pestaña").apply()
    until(lambda: _ready("ve a la pestaña de dos"))


def test_the_video_of_another_tab(chrome):
    seen = Site.seen
    with pytest.raises(AppError, match="ningún video"):
        order("pausa el video")
    order("ve a la pestaña de dos").apply()
    order("vuelve atrás").apply()
    until(lambda: _ready("pulsa ver película")).apply()
    until(lambda: "play" in seen)
    order("pausa el video").apply()
    until(lambda: seen[-1] == "pause")
    order("abre una pestaña nueva").apply()
    count = seen.count("play")
    order("reproduce la película").apply()
    until(lambda: seen.count("play") > count)


def _ready(message):
    try:
        return order(message)
    except AppError:
        return None
