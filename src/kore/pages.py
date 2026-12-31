"""Orders for the tabs and pages of Chrome, through the extension. A closed vocabulary, and no page text reaches a model."""
import json
import os
import re
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

from .browser import SITES
from .browser_host import LIMIT, folder
from .catalog import AppError, fold
from .controls import _NUM, _NUMBERS

_ERRORS = {
    "no_tab": "No encontré esa pestaña en Chrome.",
    "no_match": "No encontré eso en la página.",
    "no_video": "No encontré ningún video en Chrome.",
    "no_play": "Chrome no me dejó reproducirlo. Haz clic una vez en la página e inténtalo de nuevo.",
    "no_field": "No encontré dónde escribir en la página.",
    "no_closed": "No hay ninguna pestaña cerrada que recuperar.",
    "no_history": "Esa pestaña no tiene más páginas en esa dirección.",
    "changed": "La página cambió. Repite tu petición.",
    "blocked": "Chrome no me deja controlar esa página.",
    "timeout": "Chrome no respondió. Revisa la página antes de repetir.",
}
_MISSING = ("Para controlar páginas necesito mi extensión en esa cuenta de Chrome, con Chrome abierto. "
            "En el README, «Controlar las páginas», explico cómo ponerla.")
_SUMMARIES = {
    "close": "Cerrar la pestaña «{label}».", "show": "Ir a la pestaña «{label}».", "next": "Ir a la pestaña «{label}».",
    "previous": "Ir a la pestaña «{label}».", "new": "Abrir una pestaña nueva.", "reopen": "Recuperar la última pestaña cerrada.",
    "back": "Volver a la página anterior.", "forward": "Ir a la página siguiente.", "reload": "Recargar «{label}».",
    "mute": "Silenciar la pestaña «{label}».", "unmute": "Activar el sonido de la pestaña «{label}».",
    "play": "Reproducir el video de «{label}».", "pause": "Pausar el video de «{label}».",
    "seek": "Mover {number} segundos el video de «{label}».", "skip": "Pulsar «{label}».",
    "click": "Pulsar «{label}».", "result": "Abrir «{label}».", "type": "Escribir «{text}» en «{label}».", "scroll": "Desplazar la página.",
}
_DONE = {
    "close": "Cerré «{label}».", "show": "Aquí está «{label}».", "next": "Aquí está «{label}».", "previous": "Aquí está «{label}».",
    "new": "Pestaña nueva abierta.", "reopen": "Recuperé la pestaña.", "back": "Volví a la página anterior.",
    "forward": "Avancé a la página siguiente.", "reload": "Recargué la página.", "mute": "Pestaña silenciada.",
    "unmute": "Sonido de la pestaña activado.", "play": "Reproduciendo.", "pause": "En pausa.", "seek": "Listo.",
    "skip": "Listo.", "click": "Pulsé «{label}».", "result": "Abriendo «{label}».", "type": "Escribí «{text}».", "scroll": "Listo.",
}
# Buttons that spend money, speak for the user or cannot be undone. They always ask.
_SERIOUS = re.compile(
    r"\b(?:compr|pag(?:a|o|ue|ar)\b|pagos?\b|pedir|pedido|orden(?:ar)?\b|contrat|suscri|reserv|don(?:a|ar)\b|transfer|deposit|retir|"
    r"envi|mand|public|post(?:ea|ear)?\b|tuite|comentar|responder|compart|borr|elimin|quitar|descart|vaci|cancel|cerrar sesion|"
    r"acept|autoriz|permit|confirm|firm|instal|guard|sald|apost|vend|"
    r"buy|pay|purchase|order|checkout|subscri|donat|send|submit|publish|tweet|reply|share|delete|remove|discard|empty|"
    r"sign out|log out|accept|agree|allow|authorize|confirm|install|save|sell|bid)", re.IGNORECASE)


def _ask(address: Path, wait: float = 5, **order) -> dict:
    try:
        with socket.socket(socket.AF_UNIX) as connection:
            connection.settimeout(wait + 2)
            connection.connect(str(address))
            connection.sendall(json.dumps({**order, "wait": wait}).encode() + b"\n")
            with connection.makefile("rb") as lines:
                answer = json.loads(lines.readline(LIMIT))
    except ConnectionRefusedError:
        address.unlink(missing_ok=True)  # Left by a Chrome that did not close well.
        return {"error": "gone"}
    except (OSError, ValueError):
        return {"error": "timeout"}
    return answer if isinstance(answer, dict) else {"error": "timeout"}


def _accounts() -> list[Path]:
    """One per account of Chrome with the extension, the last one used first."""
    try:
        place = folder()
        found = [path for path in place.glob("*.sock") if path.is_socket() and path.lstat().st_uid == os.getuid()]
    except (KeyError, OSError):
        return []
    used = {path: _ask(path, 1.5, do="status") for path in found}
    return sorted((path for path, answer in used.items() if answer.get("error") != "gone"),
                  key=lambda path: -(used[path].get("focused") or 0))


def _failure(answer: dict) -> AppError:
    return AppError(_ERRORS.get(str(answer.get("error")), "Chrome no pudo hacerlo."))


@dataclass(frozen=True)
class PageStep:
    operation: str
    text: str = ""
    number: int = 0
    where: str = ""  # Words of the tab, or a known site.
    label: str = ""  # What the page calls it. Known after preparing.
    target: tuple[tuple[str, object], ...] = ()
    account: Path | None = None

    @property
    def serious(self) -> bool:
        return self.operation in {"click", "result", "skip"} and bool(_SERIOUS.search(fold(self.label)))

    def _order(self) -> dict:
        order = {"op": self.operation, "text": self.text, "number": self.number}
        if self.where:
            site = SITES.get(self.where)
            order["where"] = {"words": self.where, "host": urlsplit(site.url).hostname.removeprefix("www.") if site else ""}
        return order

    def prepare(self) -> "PageStep":
        """Find what it refers to. Nothing changes yet."""
        accounts = _accounts()
        if not accounts:
            raise AppError(_MISSING)
        failure = None
        for account in accounts:
            answer = _ask(account, do="prepare", **self._order())
            if "error" not in answer:
                tab = answer.get("tab") or {}
                label = " ".join(str(answer.get("label") or "sin título").split())[:80]
                return replace(self, label=label, account=account, target=(
                    ("tab", tab.get("id")), ("url", tab.get("url")), ("frame", answer.get("frame", 0)), ("token", answer.get("token"))))
            failure = failure or answer
            if not self.where and answer["error"] != "no_tab" and self.operation not in {"play", "pause", "seek"}:
                break  # «This page» is only the one in front.
        raise _failure(failure)

    def summary(self) -> str:
        return _SUMMARIES[self.operation].format(label=self.label, text=self.text, number=self.number)

    def describe(self) -> tuple[str, str]:
        page = urlsplit(str(dict(self.target).get("url") or "")).hostname
        return "¿Autorizas esta acción en Chrome?", self.summary() + (f"\n\nPágina: {page}" if page else "")

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        answer = _ask(self.account, do="run", **self._order(), **dict(self.target))
        if "error" in answer:
            raise _failure(answer)
        return _DONE[self.operation].format(label=self.label, text=self.text)


def play_first(url: str) -> str | None:
    """Play the first result of a search that was just opened. None without the extension."""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    accounts = _accounts()
    limit = time.monotonic() + 12
    while time.monotonic() < limit:
        accounts = accounts or _accounts()  # Chrome may be starting.
        for account in accounts:
            answer = _ask(account, 2, do="opened", host=host, url=url)
            if "error" in answer:
                continue
            answer = _ask(account, 20, do="play_first", host=host, tab=answer["tab"]["id"])
            if answer.get("error") == "profiles":
                names = ", ".join(str(name)[:40] for name in answer.get("names") or [])
                return f"Falta elegir tu perfil: {names}. Di «elige el perfil …» y repite tu petición."
            if "error" in answer:
                return "Abrí los resultados, pero no pude elegir el primero."
            return f"Puse «{' '.join(str(answer.get('label')).split())[:80]}»."
        time.sleep(0.6)
    return None


_START = (r"(?:(?:hola |oye )?kore[, :]+)?[¿¡]?(?:por favor[, ]+)?(?:(?:me )?(?:puedes|podrias) |quiero que |quiero )?")
_END = r"(?:,? (?:por favor|porfa))?[?!. ]*"
_TAB = r"(?:pestana|pagina)"
_OF = r"(?: (?:actual|activa))?(?: (?:de|del|con) (?:la |el )?(?P<where>.+?))?"
_VIDEO = r"(?:(?:el |la |los )?(?:video|videos|pelicula|serie|capitulo|episodio)(?: de (?P<where>.+?))?)"
_ORDINALS = ("primer", "segund", "tercer", "cuart", "quint", "sext", "septim", "octav")
_NTH = rf"(?:(?P<nth>{'|'.join(_ORDINALS)})[oa]? (?:video|resultado|enlace|link|opcion|pelicula|serie|cancion)|(?:video|resultado|enlace|link) (?:numero )?(?P<n>{_NUM}))"
_WHAT = r"(?:(?:el|la) (?:boton|opcion|enlace|link|casilla) (?:de |que dice )?|(?:el|la|los|las) )?"

_PATTERNS = [(operation, number, re.compile(_START + pattern + _END)) for operation, number, pattern in (
    ("close", 0, rf"(?:cierra|cerrar|cierres|cierrame|quita) (?:la |esta ){_TAB}{_OF}"),
    ("next", 0, r"(?:(?:ve|cambia|pasa) (?:a |de )(?:la )?)?(?:siguiente pestana|pestana siguiente|proxima pestana)|(?:cambia|cambiar) de pestana"),
    ("previous", 0, r"(?:(?:ve|cambia|pasa|vuelve|regresa) a (?:la )?)?(?:pestana anterior|anterior pestana)"),
    ("show", 0, r"(?:ve|vete|cambia|pasa|vuelve|regresa|muestra|muestrame) (?:a )?la pestana (?:de|del|con) (?:la |el )?(?P<where>.+?)"),
    ("new", 0, r"(?:abre|abrir|abreme) (?:una |otra )(?:pestana nueva|nueva pestana|pestana)"),
    ("reopen", 0, r"(?:reabre|reabrir|recupera|recuperar|vuelve a abrir) la (?:ultima )?pestana(?: cerrada| que cerre)?"),
    ("back", 0, r"(?:(?:ve|vuelve|regresa|volver|regresar) )(?:a la pagina anterior|(?:hacia )?atras(?: en (?:la pagina|el navegador|chrome))?)"),
    ("forward", 0, r"(?:ve|avanza) (?:hacia )?adelante(?: en (?:la pagina|el navegador|chrome))?"),
    ("reload", 0, rf"(?:recarga|recargar|refresca|actualiza) (?:la |esta ){_TAB}{_OF}"),
    ("mute", 0, r"(?:silencia|silenciar|mutea) (?:la |esta )pestana" + _OF),
    ("unmute", 0, r"(?:(?:activa|pon) el sonido de|desilencia|desmutea) (?:la |esta )pestana" + _OF),
    ("pause", 0, rf"(?:pausa|pausar|deten|para|pon en pausa) {_VIDEO}"),
    ("play", 0, rf"(?:reproduce|continua|reanuda|sigue(?: con)?|despausa|quita la pausa (?:de|a)) {_VIDEO}"),
    ("skip", 1, r"(?:(?:pon|pasa|ve|salta|cambia|reproduce)(?: a|)(?:l)? )?(?:el )?(?:siguiente (?:episodio|capitulo|video)|(?:episodio|capitulo|video) siguiente)"),
    ("skip", 0, r"(?:salta|saltar|saltate|omite|omitir|quita|brinca|brincate) (?:la |el |los )?(?:intro|introduccion|presentacion|resumen|anuncios?)"),
    ("scroll", 2, r"(?:ve|baja|vete)(?: hasta)? (?:al|el) final(?: de la pagina)?"),
    ("scroll", -2, r"(?:ve|sube|vete)(?: hasta)? (?:al|el) (?:inicio|principio)(?: de la pagina)?|sube hasta arriba"),
    ("scroll", 1, r"(?:baja|bajar|bajale)(?: mas| un poco)?(?: en| a)? la pagina|(?:desplazate|desplaza la pagina|haz scroll|scroll)(?: hacia| para)? abajo"),
    ("scroll", -1, r"(?:sube|subir|subele)(?: mas| un poco)?(?: en| a)? la pagina|(?:desplazate|desplaza la pagina|haz scroll|scroll)(?: hacia| para)? arriba"),
    ("result", 0, rf"(?:abre|abrir|pon|reproduce|entra (?:a|en)|elige|haz clic en|selecciona|ve)(?:l| el| la| al)? {_NTH}"),
    ("type", 1, r"(?:busca|buscar|buscame) (?P<text>.+) en (?:la|esta) pagina|escribe (?P<text2>.+) en el buscador(?: de la pagina)?"),
    ("type", 0, r"escribe (?P<text>.+) en (?:la pagina|el campo(?: de texto)?|el cuadro(?: de texto)?|chrome|el navegador)"),
    ("click", 0, (rf"(?:(?:haz|hacer|dale|da|hazle) )?(?:clic|click)(?: en| a| sobre) {_WHAT}(?P<text>.+?)(?: en la pagina)?"
                  rf"|(?:pulsa|pulsar|presiona|presionar|oprime)(?: en| sobre)? {_WHAT}(?P<text2>.+?)(?: en la pagina)?"
                  r"|(?:elige|entra (?:a|en|con)|entra al|selecciona|usa)(?: el| mi)? perfil (?:de |del )?(?P<text3>.+?)")),
)]
_SEEK = re.compile(rf"{_START}(?:(?P<ahead>adelanta(?:r|le)?|avanza(?:r|le)?|salta)|regresa(?:r|le)?|retrocede(?:r)?|atrasa(?:r|le)?)"
                   rf"(?: {_VIDEO})? (?P<n>{_NUM}|\d+) (?P<unit>segundos?|minutos?)(?: (?:el video|la pelicula|la serie|en el video))?{_END}")
_CLOSE_SITE = re.compile(rf"{_START}(?:cierra|cerrar|cierrame) (?P<where>{'|'.join(re.escape(name) for name in sorted(SITES, key=len, reverse=True))}){_END}")


def _amount(text: str) -> int:
    return int(text) if text.isdigit() else _NUMBERS[text]


def parse(message: str, installed: Callable[[str], object] = lambda _name: None) -> PageStep | None:
    text = " ".join(message.split())
    folded = fold(text)
    if match := _SEEK.fullmatch(folded):
        seconds = min(_amount(match["n"]) * (60 if match["unit"].startswith("minuto") else 1), 36_000)
        return PageStep("seek", number=seconds if match["ahead"] else -seconds, where=match["where"] or "")
    for operation, number, pattern in _PATTERNS:
        if not (match := pattern.fullmatch(folded)):
            continue
        groups = match.groupdict()
        if groups.get("nth"):
            number = _ORDINALS.index(groups["nth"]) + 1
        elif groups.get("n"):
            number = _amount(groups["n"])
        if operation == "result" and not 1 <= number <= 50:
            return None
        # With the accents and capital letters of the original.
        written = next((text[slice(*match.span(key))] for key in ("text", "text2", "text3") if groups.get(key)), "")
        return PageStep(operation, written.strip(" «»\"'")[:500], number, (groups.get("where") or "").strip(" «»\"'"))
    # «Cierra Netflix» is its tab, unless it is also a program.
    if (match := _CLOSE_SITE.fullmatch(folded)) and not installed(match["where"]):
        return PageStep("close", where=match["where"])
    return None
