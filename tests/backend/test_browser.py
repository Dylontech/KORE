import json
import subprocess
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from kore import apps, browser, tools, web
from kore.api import create_app
from kore.catalog import AppError
from kore.config import save_permissions
from kore.hyprland import LaunchAt, parse_open
from kore.providers import FakeProvider, RoutedProvider

CHROME = "/usr/bin/google-chrome-stable"


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    (config / "google-chrome").mkdir(parents=True)
    (config / "google-chrome/Local State").write_text(json.dumps({"profile": {"info_cache": {
        "Profile 3": {"name": "farmacia", "gaia_name": "farmacia contepec", "user_name": "f@example.com"},
        "Default": {"name": "Tu Chrome", "gaia_name": "Ana López", "user_name": "ana@example.com"},
        "Profile 1": {"name": "escuela.edu.mx"}, "--evil": {"name": "malo"}}}}))
    menu = tmp_path / "menu"
    menu.mkdir()
    for key, name in (("google-chrome", "Google Chrome"), ("steam", "Steam"), ("discord", "Discord"), ("firefox", "Firefox")):
        (menu / f"{key}.desktop").write_text(f"[Desktop Entry]\nType=Application\nName={name}\nExec=/usr/bin/true %U\n")
    monkeypatch.setattr(apps, "_DIRECTORIES", (menu,))
    monkeypatch.setattr(apps.os, "access", lambda path, _mode: path in {CHROME, "/usr/bin/firefox"})
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda command, **_: ran.append(command) or SimpleNamespace(stdout=""))
    return SimpleNamespace(ran=ran, config=config, menu=menu)


@pytest.mark.parametrize(("message", "profile", "url"), [
    ("Oye Kore, abre Netflix", "Default", "https://www.netflix.com/"),
    ("abre netflix con la cuenta farmacia", "Profile 3", "https://www.netflix.com/"),
    ("abre YouTube en Chrome con el perfil de escuela", "Profile 1", "https://www.youtube.com/"),
    ("abre youtube con la cuenta farmacia en chrome", "Profile 3", "https://www.youtube.com/"),
    ("abre gmail con mi cuenta de contepec", "Profile 3", "https://mail.google.com/"),
    ("abre la página de netflix en una pestaña nueva", "Default", "https://www.netflix.com/"),
    ("abre youtube y busca lofi", "Default", "https://www.youtube.com/results?search_query=lofi"),
    ("abre github.com/Anthropics/Repo", "Default", "https://github.com/Anthropics/Repo"),
    ("abre example punto com", "Default", "https://example.com"),
    ("abre discord en el navegador", "Default", "https://discord.com/app"),
])
async def test_sites_open_in_the_right_account(desktop, message, profile, url):
    launch = await parse_open(message, voice=True)
    assert launch.command == (CHROME, f"--profile-directory={profile}", url)


async def test_dictation_and_installed_applications(desktop):
    assert (await parse_open("abre netflis", voice=True)).name == "Netflix"
    with pytest.raises(AppError):
        await parse_open("abre netflis")
    assert (await parse_open("abre discord")).command[0] == "/usr/bin/gio"
    chrome = await parse_open("abre chrome")
    assert chrome.command == (CHROME, "--profile-directory=Default")
    assert (await parse_open("abre el navegador con la cuenta farmacia")).command[-1] == "--profile-directory=Profile 3"
    group = await parse_open("abre steam, netflix y youtube")
    assert [item.name for item in group.launches] == ["Steam", "Netflix", "YouTube"]
    placed = await parse_open("abre netflix en el escritorio 4")
    assert isinstance(placed, LaunchAt) and placed.launch.name == "Netflix"
    assert (await parse_open("abre netflix en firefox")).command == ("/usr/bin/firefox", "https://www.netflix.com/")
    window = await parse_open("abre netflix en otra ventana")
    assert "--new-window" in window.command


async def test_unknown_accounts_say_which_ones_exist(desktop):
    with pytest.raises(AppError, match="Tu Chrome, farmacia, escuela.edu.mx"):
        await parse_open("abre netflix con la cuenta trabajo")
    with pytest.raises(AppError, match="Solo puedo elegir la cuenta en Chrome"):
        await parse_open("abre steam con la cuenta farmacia")
    (desktop.config / "google-chrome/Local State").write_text("[]")
    assert (await parse_open("abre netflix")).command == (CHROME, "https://www.netflix.com/")
    assert (await parse_open("abre chrome")).command[0] == "/usr/bin/gio"
    (desktop.menu / "google-chrome.desktop").unlink()
    assert (await parse_open("abre netflix")).command[0] == "/usr/bin/firefox"


@pytest.mark.parametrize(("message", "url"), [
    ("busca Canción de Ana en YouTube", "https://www.youtube.com/results?search_query=Canci%C3%B3n%20de%20Ana"),
    ("kore, pon stranger things en netflix", "https://www.netflix.com/search?q=stranger%20things"),
    ("busca en mercado libre teclado & ratón", "https://listado.mercadolibre.com.mx/teclado%20%26%20rat%C3%B3n"),
    ("busca gatos en el navegador", "https://www.google.com/search?q=gatos"),
])
def test_searches_inside_a_site(message, url):
    assert browser.parse_search(message)[0].url == url


@pytest.mark.parametrize("message", [
    "busca noticias de Linux", "busca en google noticias", "busca noticias en internet", "pon el volumen al 20",
    "pon chrome en el escritorio 3", "busca quién fundó netflix"])
def test_other_searches_stay_as_they_were(message):
    assert browser.parse_search(message) is None
    if message.startswith("busca"):
        assert web.search_query(message)


async def test_the_chosen_account_is_remembered(desktop):
    assert "Tu Chrome · la que uso" in browser.obey("¿Qué cuentas de Chrome tengo?")
    assert "«farmacia»" in browser.obey("Kore, usa la cuenta farmacia para Netflix")
    assert (await parse_open("abre netflix")).command[1] == "--profile-directory=Profile 3"
    assert browser.parse_search("pon dark en netflix") and apps.open_site("Netflix", "dark").profile == "farmacia"
    assert (await parse_open("abre youtube")).command[1] == "--profile-directory=Default"
    browser.obey("usa la cuenta escuela por defecto")
    assert (await parse_open("abre chrome")).command[1] == "--profile-directory=Profile 1"
    assert browser.obey("usa la cuenta farmacia para pagar la luz") is None
    with pytest.raises(AppError):
        browser.obey("usa la cuenta trabajo para netflix")


def test_the_api_only_opens_known_sites(desktop):
    assert tools._action("abrir_sitio", {"sitio": "YouTube", "busqueda": "lofi"}, {}).name == "YouTube: «lofi»"
    with pytest.raises(AppError):
        tools._action("abrir_sitio", {"sitio": "https://evil.example"}, {})


async def test_from_the_chat_with_permission_and_in_a_routine(desktop):
    async def post(message, **changes):
        body = {"session_id": "s", "request_id": f"r{abs(hash(message))}", "message": message, **changes}
        return (await client.post("/v1/chat", json=body)).json()

    async with AsyncClient(transport=ASGITransport(app=create_app(RoutedProvider(FakeProvider(), None))),
                           base_url="http://kore") as client:
        asked = await post("abre netflix")
        assert asked["approval_kind"] == "launch" and "Tu Chrome" in asked["approval_scope"] and not desktop.ran
        done = await post("abre netflix", decision="launch", approval_id=asked["approval_id"])
        assert done["reply"] == "Abriendo Netflix con la cuenta «Tu Chrome»."
        assert desktop.ran[-1][-3:] == [CHROME, "--profile-directory=Default", "https://www.netflix.com/"]
        routine = "guarda rutina noche: abre netflix con la cuenta farmacia; abre steam"
        asked = await post(routine)
        await post(routine, decision="routine", approval_id=asked["approval_id"])
        desktop.ran.clear()
        assert "2 solicitudes" in (await post("ejecuta rutina noche"))["reply"]
        assert desktop.ran[0][-2:] == ["--profile-directory=Profile 3", "https://www.netflix.com/"]
    save_permissions(True)
    async with AsyncClient(transport=ASGITransport(app=create_app(RoutedProvider(FakeProvider(), None))),
                           base_url="http://kore") as client:
        assert (await post("busca lofi en youtube"))["reply"] == "Abriendo YouTube: «lofi» con la cuenta «Tu Chrome»."
