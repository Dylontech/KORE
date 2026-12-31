import json
import socket
from threading import Thread

import pytest
from httpx import ASGITransport, AsyncClient

from kore import browser, pages
from kore.api import create_app
from kore.catalog import AppError
from kore.config import save_permissions
from kore.controls import parse_control
from kore.providers import FakeProvider, RoutedProvider


@pytest.mark.parametrize(("message", "expected"), [
    ("Oye Kore, haz clic en Iniciar sesión", ("click", "Iniciar sesión", 0, "")),
    ("dale click a Suscribirse en la página", ("click", "Suscribirse", 0, "")),
    ("pulsa el botón Más información", ("click", "Más información", 0, "")),
    ("elige el perfil de Dylon", ("click", "Dylon", 0, "")),
    ("pon el segundo video", ("result", "", 2, "")),
    ("abre el resultado tres", ("result", "", 3, "")),
    ("adelanta treinta segundos", ("seek", "", 30, "")),
    ("regresa 2 minutos la película", ("seek", "", -120, "")),
    ("pausa el video de YouTube", ("pause", "", 0, "youtube")),
    ("continúa la serie", ("play", "", 0, "")),
    ("salta la intro", ("skip", "", 0, "")),
    ("pon el siguiente capítulo", ("skip", "", 1, "")),
    ("cierra la pestaña", ("close", "", 0, "")),
    ("Cierra la pestaña de Netflix, por favor", ("close", "", 0, "netflix")),
    ("cierra netflix", ("close", "", 0, "netflix")),
    ("cambia a la pestaña de GitHub", ("show", "", 0, "github")),
    ("siguiente pestaña", ("next", "", 0, "")),
    ("abre una pestaña nueva", ("new", "", 0, "")),
    ("baja en la página", ("scroll", "", 1, "")),
    ("ve al final de la página", ("scroll", "", 2, "")),
    ("busca Café Tacvba en esta página", ("type", "Café Tacvba", 1, "")),
    ("escribe Hola, ¿qué tal? en la página", ("type", "Hola, ¿qué tal?", 0, "")),
    ("vuelve atrás", ("back", "", 0, "")),
])
def test_orders(message, expected):
    step = pages.parse(message)
    assert (step.operation, step.text, step.number, step.where) == expected


@pytest.mark.parametrize("message", [
    "pausa la música", "siguiente canción", "sube el volumen", "baja un poco el brillo", "cierra esta ventana", "cierra steam",
    "abre netflix", "escribe un poema", "busca noticias en internet", "crea una página web", "ve al escritorio 2",
    "guarda rutina x: abre steam", "resume la página 3 de notas.txt", "explica el primer resultado de la ecuación", "usa la cuenta farmacia"])
def test_other_messages_are_not_for_the_page(message):
    assert pages.parse(message) is None


def test_neighbours_keep_their_orders():
    assert parse_control("pausa la música") and parse_control("siguiente canción")
    assert pages.parse("cierra spotify", lambda name: name == "spotify") is None
    assert browser.parse_search("pon Dark en Netflix")[1].play and not browser.parse_search("busca Dark en Netflix")[1].play


@pytest.fixture
def chrome(tmp_path, monkeypatch):
    """Answers like the program that Chrome starts."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    place = tmp_path / "kore/browser"
    place.mkdir(parents=True)
    orders, answers = [], {}

    def serve(server):
        while True:
            try:
                client, _ = server.accept()
            except OSError:
                return
            with client, client.makefile("rb") as lines:
                order = json.loads(lines.readline())
                orders.append(order)
                client.sendall(json.dumps(answers.get(order["do"], {})).encode() + b"\n")

    server = socket.socket(socket.AF_UNIX)
    server.bind(str(place / "1.sock"))
    server.listen()
    Thread(target=serve, args=(server,), daemon=True).start()
    yield orders, answers
    server.close()


def test_a_closed_browser_and_errors(chrome, tmp_path):
    orders, answers = chrome
    stale = tmp_path / "kore/browser/2.sock"
    with socket.socket(socket.AF_UNIX) as closed:
        closed.bind(str(stale))
    answers["prepare"] = {"error": "no_match"}
    with pytest.raises(AppError, match="No encontré eso"):
        pages.parse("pulsa algo").prepare()
    assert not stale.exists() and [order["do"] for order in orders] == ["status", "prepare"]
    answers["opened"], answers["play_first"] = {"tab": {"id": 4}}, {"error": "profiles", "names": ["Ana", "Luis"]}
    assert "Ana, Luis" in pages.play_first("https://www.netflix.com/search?q=dark")
    assert orders[-1]["host"] == "netflix.com" and orders[-1]["tab"] == 4


def test_without_the_extension(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    with pytest.raises(AppError, match="mi extensión"):
        pages.parse("pulsa algo").prepare()


async def test_serious_buttons_ask_even_without_permissions(chrome):
    orders, answers = chrome
    save_permissions(True)
    tab = {"id": 7, "url": "https://tienda.example/carrito?x=1", "title": "Tienda"}
    async with AsyncClient(transport=ASGITransport(app=create_app(RoutedProvider(FakeProvider(), None))),
                           base_url="http://kore") as client:
        async def post(number, message, **changes):
            body = {"session_id": "s", "request_id": f"r{number}", "message": message, **changes}
            return (await client.post("/v1/chat", json=body)).json()

        answers["prepare"] = {"tab": tab, "label": "Más fotos", "token": "a", "frame": 0}
        assert (await post(1, "pulsa más fotos"))["reply"] == "Pulsé «Más fotos»."
        answers["prepare"] = {"tab": tab, "label": "Comprar ahora", "token": "b", "frame": 0}
        orders.clear()
        asked = await post(2, "pulsa continuar")  # What counts is the button, not what was said.
        assert asked["approval_kind"] == "desktop" and "Comprar ahora" in asked["approval_scope"]
        assert "tienda.example" in asked["approval_scope"] and [order["do"] for order in orders] == ["status", "prepare"]
        await post(2, "pulsa continuar", decision="desktop", approval_id=asked["approval_id"])
        assert orders[-1]["do"] == "run" and orders[-1]["token"] == "b" and orders[-1]["url"] == tab["url"]
