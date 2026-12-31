"""Known web sites and the accounts (profiles) of Chrome. Nothing here opens anything."""
import difflib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from .catalog import AppError, fold, normalize
from .config import config_path, write_private


@dataclass(frozen=True)
class Site:
    label: str
    url: str
    search: str = ""  # Followed by the text.

    def find(self, text: str) -> "Site":
        if not self.search:
            raise AppError(f"No sé buscar dentro de {self.label}. Di «abre {self.label}».")
        text = " ".join(text.split())[:200]
        return Site(f"{self.label}: «{text}»", self.search + quote(text, safe=""))


_SITES = (
    (Site("Netflix", "https://www.netflix.com/", "https://www.netflix.com/search?q="), "netflix"),
    (Site("YouTube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query="), "youtube", "you tube", "yutub"),
    (Site("YouTube Music", "https://music.youtube.com/", "https://music.youtube.com/search?q="), "youtube music", "you tube music"),
    (Site("Prime Video", "https://www.primevideo.com/", "https://www.primevideo.com/search?phrase="), "prime video", "amazon prime"),
    (Site("Disney+", "https://www.disneyplus.com/"), "disney", "disney+", "disney plus"),
    (Site("HBO Max", "https://www.hbomax.com/"), "hbo", "hbo max", "max"),
    (Site("Crunchyroll", "https://www.crunchyroll.com/", "https://www.crunchyroll.com/search?q="), "crunchyroll", "crunchy roll"),
    (Site("Twitch", "https://www.twitch.tv/", "https://www.twitch.tv/search?term="), "twitch"),
    (Site("Spotify", "https://open.spotify.com/", "https://open.spotify.com/search/"), "spotify"),
    (Site("Google", "https://www.google.com/", "https://www.google.com/search?q="), "google"),
    (Site("Gmail", "https://mail.google.com/", "https://mail.google.com/mail/#search/"), "gmail"),
    (Site("Google Drive", "https://drive.google.com/", "https://drive.google.com/drive/search?q="), "google drive", "drive"),
    (Site("Google Calendar", "https://calendar.google.com/"), "google calendar"),
    (Site("Google Maps", "https://www.google.com/maps", "https://www.google.com/maps/search/"), "google maps", "maps"),
    (Site("Google Classroom", "https://classroom.google.com/"), "google classroom", "classroom"),
    (Site("Google Meet", "https://meet.google.com/"), "google meet", "meet"),
    (Site("WhatsApp Web", "https://web.whatsapp.com/"), "whatsapp web", "whatsapp"),
    (Site("Facebook", "https://www.facebook.com/", "https://www.facebook.com/search/top?q="), "facebook"),
    (Site("Instagram", "https://www.instagram.com/"), "instagram"),
    (Site("TikTok", "https://www.tiktok.com/", "https://www.tiktok.com/search?q="), "tiktok", "tik tok"),
    (Site("X", "https://x.com/", "https://x.com/search?q="), "x", "twitter"),
    (Site("Reddit", "https://www.reddit.com/", "https://www.reddit.com/search/?q="), "reddit"),
    (Site("Discord", "https://discord.com/app"), "discord"),
    (Site("GitHub", "https://github.com/", "https://github.com/search?q="), "github", "git hub"),
    (Site("ChatGPT", "https://chatgpt.com/"), "chatgpt", "chat gpt"),
    (Site("Claude", "https://claude.ai/"), "claude"),
    (Site("Amazon", "https://www.amazon.com.mx/", "https://www.amazon.com.mx/s?k="), "amazon"),
    (Site("Mercado Libre", "https://www.mercadolibre.com.mx/", "https://listado.mercadolibre.com.mx/"), "mercado libre", "mercadolibre"),
    (Site("Wikipedia", "https://es.wikipedia.org/", "https://es.wikipedia.org/w/index.php?search="), "wikipedia"),
)
SITES = {name: site for site, *names in _SITES for name in names}
PLAYABLE = {"Netflix", "YouTube"}  # Where the extension knows how to choose a result.
LABELS = tuple(site.label for site, *_ in _SITES)

# How each browser is named, and its launcher IDs with the program behind them.
BROWSERS = {
    "chrome": (("google-chrome", "/usr/bin/google-chrome-stable"), ("com.google.Chrome", "/usr/bin/google-chrome-stable")),
    "chromium": (("chromium", "/usr/bin/chromium"),),
    "brave": (("brave-browser", "/usr/bin/brave-browser"), ("brave-origin-nightly", "/usr/bin/brave-origin-nightly")),
    "firefox": (("firefox", "/usr/bin/firefox"),),
}

_WHO = (r",? (?:con|en|desde|usando) (?:la |el |mi )?(?:cuenta|perfil) (?:de |del )?(?:(?:google|chrome) )?(?:de |del |la |el )?"
        r"(?P<who>[^,;]+)$")
_WHERE = r" en (?:el |mi )?(?P<where>navegador|google chrome|chrome|chromium|brave|firefox)$"
_TAB = r" en (?:una |otra )?(?:nueva )?pestana(?: nueva)?$"
_ADDRESS = re.compile(r"(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}(?::\d{1,5})?(?:[/?#][^\s\\\"<>]*)?", re.IGNORECASE)
_START = r"(?:(?:hola |oye )?kore[, :]+)?[¿¡]?(?:por favor[, ]+)?(?:(?:me )?(?:puedes|podrias) |quiero (?:que )?)?"
_FIND = r"(?:busca(?:r|me|s)?|busques|(?P<play>pon(?:er|me|gas)?|reproduce(?:me)?|reproducir|ver))"
_END = r"(?:,? (?:por favor|porfa))?[?!. ]*"


@dataclass(frozen=True)
class Choice:
    """Where to open something, as the user said it."""
    account: str = ""
    browser: str = ""  # A key of BROWSERS.
    play: bool = False  # The first result, not only the list.
    explicit: bool = False  # It has to be a web page, even if there is an application with that name.


def split_choice(text: str) -> tuple[str, Choice]:
    """«netflix en chrome con la cuenta farmacia» → «netflix» and the rest. The text is already normalized."""
    account = browser = ""
    explicit = False
    for _ in range(3):
        if match := re.search(_TAB, text):
            explicit = True
        elif not browser and (match := re.search(_WHERE, text)):
            explicit = True
            browser = {"navegador": "any", "google chrome": "chrome"}.get(match["where"], match["where"])
        elif not account and (match := re.search(_WHO, text)):
            # «con la cuenta farmacia en chrome»: the browser comes last.
            who = match["who"]
            if inner := re.search(_WHERE, who):
                text = text[:match.start()] + inner[0] + text[match.start():len(text) - len(inner[0])]
                continue
            account = who.strip()
        else:
            break
        text = text[:match.start()]
    return text, Choice(account, "" if browser == "any" else browser, explicit=explicit or bool(account))


def address(target: str, message: str) -> Site | None:
    """A web address the user wrote, with the capital letters of the original message."""
    spoken = re.sub(r" punto (?=[a-z]{2,})", ".", target)
    if not _ADDRESS.fullmatch(spoken):
        return None
    url = next((found[0] for found in _ADDRESS.finditer(message) if normalize(found[0]).rstrip(".,") == spoken), spoken)
    url = url.rstrip(".,")
    if not re.match(r"https?://", url, re.IGNORECASE):
        url = f"https://{url}"
    return Site(re.sub(r"^https?://(?:www\.)?", "", url, flags=re.IGNORECASE)[:80], url)


def similar(name: str) -> Site | None:
    """For dictation: «netflis»."""
    found = difflib.get_close_matches(name, [key for key in SITES if len(key) > 4], n=1, cutoff=0.82)
    return SITES[found[0]] if found else None


def parse_search(message: str) -> tuple[Site, Choice] | None:
    """«Busca lofi en YouTube». «En Google» stays as the web search that Kore answers by herself."""
    text = " ".join(message.split())
    names = "|".join(re.escape(name) for name in sorted(SITES, key=len, reverse=True) if name != "google")
    where = rf"(?P<site>{names}|(?:el |mi )?navegador|chrome|google chrome)"
    who = r"(?:,? (?:con|en|desde|usando) (?:la |el |mi )?(?:cuenta|perfil) (?:de |del )?(?P<who>[^,;?!.]+?))?"
    folded = fold(text)
    for pattern in (rf"{_START}{_FIND} en {where} (?P<text>.+?){who}{_END}", rf"{_START}{_FIND} (?P<text>.+) en {where}{who}{_END}"):
        if match := re.fullmatch(pattern, folded):
            site = SITES.get(match["site"], SITES["google"])
            return site.find(text[slice(*match.span("text"))]), Choice((match["who"] or "").strip(), play=bool(match["play"]), explicit=True)
    return None


@dataclass(frozen=True)
class Profile:
    folder: str
    name: str
    names: tuple[str, ...]


def profiles() -> list[Profile]:
    """The accounts of Chrome, the main one first."""
    path = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "google-chrome/Local State"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["profile"]["info_cache"].items()
        found = [Profile(folder, row["name"], tuple(normalize(row[key]) for key in ("name", "gaia_name", "user_name")
                                                    if isinstance(row.get(key), str) and row[key]))
                 for folder, row in rows
                 if re.fullmatch(r"Default|Profile \d{1,4}", folder) and isinstance(row.get("name"), str)]
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError):
        return []
    return sorted(found, key=lambda profile: profile.folder != "Default")


def _choose(who: str, found: list[Profile]) -> Profile:
    who = normalize(who).strip("«»\"' ")
    if not found:
        raise AppError("No encontré cuentas de Chrome en este equipo.")
    if who in {"principal", "personal"}:
        return found[0]
    for matches in ([p for p in found if who in p.names],
                    [p for p in found if any(re.search(rf"\b{re.escape(who)}\b", name) for name in p.names)]):
        if len(matches) == 1:
            return matches[0]
        if matches:
            break
    raise AppError(f"{'Varias cuentas coinciden' if matches else 'No encontré una cuenta de Chrome'} con «{who}». "
                   f"Tienes: {', '.join(p.name for p in found)}.")


def _settings_path() -> Path:
    return config_path().with_name("browser.json")


def _load() -> dict[str, str]:
    """The folder of the account for each site. The empty name is for all the others."""
    try:
        values = json.loads(_settings_path().read_text(encoding="utf-8"))
        return {key: value for key, value in values.items() if isinstance(value, str)}
    except (OSError, UnicodeError, ValueError, AttributeError):
        return {}


def profile_for(account: str = "", label: str = "") -> Profile | None:
    """None when there is nothing to choose."""
    found = profiles()
    if account:
        return _choose(account, found)
    if len(found) < 2:
        return None
    saved, by_folder = _load(), {profile.folder: profile for profile in found}
    return by_folder.get(saved.get(label.split(":")[0], "")) or by_folder.get(saved.get("", "")) or found[0]


_LIST = re.compile(r"(?:(?:cuales son |lista |dime |muestra )?mis|que) (?:cuentas|perfiles) (?:de(?:l)? |en (?:el )?)(?:chrome|navegador)(?: tengo)?")
_USE = re.compile(r"(?:usa|usar|elige)(?: siempre)? (?:la |el |mi )?(?:cuenta|perfil) (?:de |del )?(?P<who>.+?)"
                  r"(?: (?P<all>por defecto|siempre)| (?:para(?: abrir)?|en|con) (?:el |la )?(?P<what>.+))")


def obey(message: str) -> str | None:
    """Which account to use from now on, or the list of them."""
    text = re.sub(r"^(?:(?:hola |oye )?kore[, :]+)", "", normalize(message)).strip("¿?¡!., ")
    if _LIST.fullmatch(text):
        found, saved = profiles(), _load()
        if not found:
            return "No encontré cuentas de Chrome en este equipo."
        main = profile_for() or found[0]
        lines = [f"- {p.name}" + (" · la que uso si no dices otra" if p == main else "")
                 + "".join(f" · {label}" for label, folder in saved.items() if label and folder == p.folder) for p in found]
        return "Tus cuentas de Chrome:\n" + "\n".join(lines) + "\n\nPuedes decir «usa la cuenta " + found[-1].name + " para Netflix»."
    if not (match := _USE.fullmatch(text)):
        return None
    what = match["what"]
    label = "" if match["all"] or what in {"chrome", "google chrome", "navegador", "todo"} else SITES[what].label if what in SITES else None
    if label is None:
        return None
    profile = _choose(match["who"], profiles())
    values = _load() | {label: profile.folder}
    try:
        write_private(_settings_path(), json.dumps(values, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError as exc:
        raise AppError("No pude guardar la cuenta elegida.") from exc
    return f"De acuerdo, abriré {label or 'Chrome'} con la cuenta «{profile.name}»."
