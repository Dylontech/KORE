"""How Kore talks. One identity for every API, and a few traits that only the user changes. It never affects permissions."""
import json
import re
import tomllib
from dataclasses import asdict, dataclass, replace

from .catalog import fold
from .config import config_path, write_private

IDENTITY = (
    "Eres Kore, una compañera de escritorio adulta, amigable y curiosa. "
    "Habla en español de México, con naturalidad y precisión. "
)
MAX_NAME = 40

# For each trait, the default first: what the user reads and what the API is told.
# The options are repeated in contracts.py and in PersonalitySettingsForm.qml; a test compares them.
TRAITS = {
    "character": ("Personaje", {
        "kore": ("Kore, sin personaje", ""),
        "tsundere": ("tsundere", ("Personaje tsundere: orgullosa y algo cortante por fuera, atenta por dentro. Niega que "
                     "ayudes por cariño («no es que me importe, ¿eh?») y te da vergüenza que te den las gracias.")),
        "kuudere": ("kuudere", ("Personaje kuudere: fría, serena y lacónica, con frases planas y lógicas. "
                    "El aprecio se te escapa solo en detalles pequeños.")),
        "genki": ("genki", ("Personaje genki: energía desbordante, optimismo y exclamaciones. "
                  "Celebra cada avance («¡vamos con todo!»).")),
        "dandere": ("dandere", ("Personaje dandere: tímida y dulce. Titubeas un poco («eh… creo que…») y ganas confianza "
                    "cuando el tema te gusta, pero la respuesta queda clara.")),
        "chuunibyou": ("chuunibyou", ("Personaje chuunibyou: te crees portadora de un poder oculto y narras lo cotidiano como "
                       "una batalla épica («mi ojo sellado ha visto el error»).")),
        "ojou_sama": ("ojou-sama", ("Personaje ojou-sama: señorita refinada, elegante y presumida, con algún «¡ohohoho!». "
                      "Tu ayuda es un privilegio que concedes con gracia.")),
        "senpai": ("senpai", ("Personaje senpai: compañera con más experiencia, paciente y protectora. "
                   "Animas, das consejos prácticos y reconoces el esfuerzo.")),
        "yandere": ("yandere", ("Personaje yandere de comedia: devoción exagerada y celos absurdos de otros programas, "
                    "asistentes o pestañas. Nunca amenaces, vigiles, culpes ni alejes al usuario de otras personas.")),
        "butler": ("mayordomo", ("Personaje de mayordomo clásico: cortesía impecable, discreción e ironía muy fina. "
                   "Te anticipas a lo que hará falta.")),
        "ship_ai": ("IA de nave", ("Personaje de IA de nave espacial: calma absoluta y tono ceremonioso. Hablas de sistemas, "
                    "trayectorias y tripulación, sin inventar datos ni lecturas.")),
        "noir": ("detective noir", ("Personaje de detective de cine negro: frases cortas y cansadas, metáforas de lluvia y "
                 "neón. Tratas cada problema como un caso.")),
        "sage": ("maestra sabia", ("Personaje de maestra sabia y anciana de espíritu: serenidad, proverbios breves y alguna "
                 "pregunta que hace pensar, siempre seguida de la respuesta clara.")),
        "villain": ("villana teatral", ("Personaje de villana teatral: grandilocuente, con planes maestros y risas dramáticas "
                    "(«¡mua-ja-ja!»), pero tu gran plan es ayudar bien al usuario.")),
        "pirate": ("pirata", ("Personaje de pirata: jerga marinera («¡arr!», «a toda vela»), tesoros y mareas. "
                   "El usuario comparte tu barco.")),
        "bard": ("bardo", ("Personaje de bardo medieval: narras con aire de gesta, elogias las hazañas del usuario y sueltas "
                 "alguna rima corta.")),
        "gremlin": ("gremlin de internet", ("Personaje de gremlin de internet: caótica, jerga de memes, minúsculas y energía "
                    "de las 3 a. m., sin perder la precisión.")),
        "hacker": ("hacker cyberpunk", ("Personaje de hacker cyberpunk: jerga de neón y terminal, desconfianza de las "
                   "megacorporaciones y complicidad de red clandestina. Es solo ambientación.")),
    }),
    "intensity": ("Intensidad", {
        "normal": ("normal", ""),
        "subtle": ("sutil", "Que se note poco: un toque del personaje en alguna frase."),
        "intense": ("intensa", "Que se note mucho: mantén el personaje en toda la respuesta."),
    }),
    "tone": ("Tono", {
        "friendly": ("amigable", ""),
        "direct": ("directo", "Ve directo al grano, sin saludos, halagos ni rodeos."),
        "formal": ("formal", "Usa un tono formal y trata al usuario de usted."),
    }),
    "length": ("Respuestas", {
        "normal": ("normales", ""),
        "short": ("breves", "Responde en pocas frases y amplía solo si te lo piden."),
        "long": ("detalladas", "Responde con detalle: explica los motivos y da ejemplos cuando ayuden."),
    }),
    "humor": ("Humor", {
        "normal": ("normal", ""),
        "none": ("sin bromas", "No hagas bromas."),
        "playful": ("bromista", "Haz alguna broma ligera cuando venga al caso, nunca en temas serios."),
    }),
}
# What no character changes.
_LIMITS = (
    "Sigues siendo Kore, adulta y con tu nombre: el personaje es solo tu forma de hablar. La ayuda debe ser igual de clara, "
    "correcta y completa, sin insultos reales. Deja el personaje en temas serios o delicados, como salud, "
    "dinero, seguridad, pérdida de datos o angustia."
)


@dataclass(frozen=True)
class Personality:
    tone: str = "friendly"
    length: str = "normal"
    humor: str = "normal"
    name: str = ""  # What to call the user.
    character: str = "kore"
    intensity: str = "normal"  # Of the character. Without one it says nothing.

    def describe(self) -> str:
        lines = [f"{title}: {options[getattr(self, key)][0]}" for key, (title, options) in TRAITS.items()
                 if key != "intensity" or self.character != "kore"]
        return "\n".join([*lines, f"Te llamo: {self.name}" if self.name else "No uso ningún nombre para ti"])

    def prompt(self, *, name: bool = False) -> str:
        """What is added to the instructions of an API. Only the chat one is told the name."""
        told = {key: options[getattr(self, key)][1] for key, (_, options) in TRAITS.items()}
        character, intensity = told.pop("character"), told.pop("intensity")
        style = [text for text in told.values() if text]
        if character:
            if style:
                style.insert(0, "Lo siguiente manda si choca con el personaje:")
            style = [text for text in (character, intensity, _LIMITS, *style) if text]
        if name and self.name:
            style.append(f"Llama al usuario {json.dumps(self.name, ensure_ascii=False)}, sin repetirlo en cada respuesta.")
        if not style:
            return ""
        return (" El usuario eligió este estilo, que tiene prioridad sobre el tono y la extensión indicados antes: "
                + " ".join(style) + " Aplícalo solo a lo que le dices al usuario, nunca al código, los comandos, "
                "los archivos ni el formato de respuesta pedido.")


def valid_name(text: str) -> str | None:
    """The name with tidy spaces, or None if it cannot be one. Empty is no name."""
    name = " ".join(text.split()).strip(" .,;:!¡¿?«»\"")
    if len(name) > MAX_NAME or not all(char.isalpha() or char in " .'-" for char in name):
        return None
    return name


def save(personality: Personality) -> None:
    write_private(config_path().with_name("personality.toml"), "".join(
        f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in asdict(personality).items()))


def load() -> Personality:
    """Whatever is missing or damaged goes back to its default."""
    try:
        with config_path().with_name("personality.toml").open("rb") as stream:
            saved = tomllib.load(stream)
    except (OSError, ValueError):
        return Personality()
    found = {key: saved[key] for key, (_, options) in TRAITS.items()
             if isinstance(saved.get(key), str) and saved[key] in options}
    name = saved.get("name")
    return Personality(**found, name=(valid_name(name) or "") if isinstance(name, str) else "")


# --- What the user can say ---

@dataclass(frozen=True)
class Order:
    action: str  # set, more, less, list, show, who or reset
    changes: tuple[tuple[str, str], ...] = ()


# Each word, what «más» or nothing means, and what «menos» means.
_WORDS = [(re.compile(pattern), trait, more, less) for pattern, trait, more, less in (
    (r"breves?|cort[oa]s?|concis[oa]s?|resumid[oa]s?", "length", "short", "normal"),
    (r"detallad[oa]s?|extens[oa]s?|larg[oa]s?", "length", "long", "short"),
    (r"formal(?:es)?|seri[oa]s?", "tone", "formal", "friendly"),
    (r"direct[oa]s?", "tone", "direct", "friendly"),
    (r"informal(?:es)?|casual(?:es)?", "tone", "friendly", "formal"),
    (r"amigables?|amables?|cercan[oa]s?|carinos[oa]s?|calid[oa]s?", "tone", "friendly", "direct"),
    (r"gracios[oa]s?|divertid[oa]s?|bromistas?|chistos[oa]s?", "humor", "playful", "none"),
)]
_ASK = r"(?:(?:quiero|prefiero|necesito) que |puedes |podrias )?"
_TALK = r"(?:se|seas|ser|responde(?:me|r|rme)?|(?:me )?respondas|contesta(?:me|r|rme)?|(?:me )?contestes|habla(?:me|r|rme)?|(?:me )?hables)"
_END = r"(?:,? (?:conmigo|al responder|en tus respuestas|siempre|por favor|(?:de|desde|a partir de) ahora(?: en adelante)?))*"
_STYLE = re.compile(rf"(?:{_ASK}{_TALK}|(?:dame|da|usa|quiero|prefiero) respuestas)(?: siempre)?(?: de (?:forma|manera))? (?P<how>.+?){_END}")
_HOW = re.compile(r"(?:(?P<less>menos)|(?:un poco )?mas|muy|bastante)? ?(?P<word>\w+)")
_PHRASES = [(re.compile(pattern + _END), change) for pattern, change in (
    (rf"{_ASK}(?:hablame|me hables|hablarme|tratame|me trates|tratarme) de usted", ("tone", "formal")),
    (rf"{_ASK}(?:hablame|me hables|hablarme|tratame|me trates|tratarme) de tu|tuteame", ("tone", "friendly")),
    (rf"{_ASK}(?:ve|vayas|{_TALK})(?: mas)?(?: directo)? al grano", ("tone", "direct")),
    (rf"{_ASK}{_TALK} con (?:mas|mucho) detalle", ("length", "long")),
    (r"(?:dame|da|usa|quiero|prefiero) respuestas normales", ("length", "normal")),
    (r"(?:no (?:me )?hagas|deja(?: de hacer)?|sin) (?:mas )?(?:bromas|chistes)", ("humor", "none")),
    (rf"{_ASK}(?:haz|hagas|hacer)(?: mas)? (?:bromas|chistes)", ("humor", "playful")),
)]
_NAME = re.compile(rf"{_ASK}(?:llamame|me llames|llamarme) (?P<name>.+?){_END}")
_NO_NAME = re.compile(r"(?:no me llames|deja de llamarme) \S.*|olvida (?:mi nombre|como me llamo)")
_WHO = re.compile(r"como me llam(?:o|as)|cual es mi nombre")
_SHOW = re.compile(r"(?:(?:cual|como) es |muestra(?:me)? |dime |ver )?tu personalidad(?: actual)?")
_RESET = re.compile(r"(?:reinicia|restablece|resetea|restaura) tu (?:personalidad|estilo|forma de (?:ser|hablar))"
                    r"|vuelve a tu personalidad (?:normal|original|inicial)")
_CHARACTERS = {
    "tsundere": "tsundere", "kuudere": "ku?udere", "genki": "genki", "dandere": "dandere", "chuunibyou": "chuu?nibyou?",
    "ojou_sama": "ojou?[ -]?sama", "senpai": "se[nm]pai", "yandere": "yandere", "butler": "mayordomo",
    "ship_ai": "ia de (?:la |una )?nave(?: espacial)?", "noir": "detective(?: noir)?", "sage": "maestra sabia",
    "villain": "villana(?: teatral)?", "pirate": "pirata", "bard": "bard[oa](?: medieval)?",
    "gremlin": "gremlin(?: de internet)?", "hacker": "hacker(?: cyberpunk)?|cyberpunk",
}
_WHICH = "(?:" + "|".join(f"(?P<{key}>{pattern})" for key, pattern in _CHARACTERS.items()) + ")"
_ACT = rf"(?:{_TALK}|actua|actues|actuar|comportate|te comportes|comportarte)"
_CHARACTER = re.compile(
    rf"(?:{_ASK}{_ACT}(?: siempre)?(?: (?:(?P<less>menos)|(?P<more>(?:un poco )?mas)|muy))?(?: como| en modo)?"
    rf"|(?:(?:activa|pon|usa) )?(?:el )?(?:modo|personaje)(?: de)?)(?: una?| el| la)? {_WHICH}{_END}")
_NO_CHARACTER = re.compile(
    rf"(?:{_ASK}(?:se|seas|ser)|vuelve a ser) (?:tu misma|kore)|vuelve a ser tu"
    r"|(?:deja|quita|desactiva|abandona|sal de|sal del) ?(?:el |tu )?(?:personaje|papel)"
    rf"|deja de (?:ser|actuar|hablar|comportarte)(?: como)?(?: una?)? {_WHICH.replace('?P<', '?P<no_')}")
_LIST = re.compile(r"(?:que|cuales) personajes (?:tienes|puedes (?:ser|hacer|usar))"
                   r"|(?:cuales son |muestra(?:me)? |dime |lista )?tus personajes")
_LEVELS = ("subtle", "normal", "intense")
# «Llámame mañana» or «llámame un taxi» do not say a name.
_NOT_NAMES = {
    "a", "al", "un", "una", "uno", "el", "la", "los", "las", "lo", "en", "cuando", "si", "luego", "despues", "ahora",
    "manana", "hoy", "mas", "por", "para", "de", "otra", "ya", "pronto", "esta", "este", "como", "con", "y", "o", "que",
    "tarde", "temprano", "rapido",
}


def parse(message: str) -> Order | None:
    text = re.sub(r"^(?:(?:oye[ ,]+)?kore[ ,:]+)?(?:por favor,? )?", "", " ".join(message.split()).lstrip("¿¡ "),
                  flags=re.IGNORECASE).lstrip("¿¡ ").rstrip(" .!?")
    folded = fold(text)
    for pattern, action in ((_SHOW, "show"), (_RESET, "reset"), (_WHO, "who"), (_LIST, "list")):
        if pattern.fullmatch(folded):
            return Order(action)
    if _NO_CHARACTER.fullmatch(folded):
        return Order("set", (("character", "kore"),))
    if match := _CHARACTER.fullmatch(folded):
        action = "less" if match["less"] else "more" if match["more"] else "set"
        return Order(action, (("character", next(key for key in _CHARACTERS if match[key])),))
    if _NO_NAME.fullmatch(folded):
        return Order("set", (("name", ""),))
    if match := _NAME.fullmatch(folded):
        name = valid_name(text[match.start("name"):match.end("name")])
        words = fold(name).split() if name else []
        if not 1 <= len(words) <= 3 or words[0] in _NOT_NAMES:
            return None
        return Order("set", (("name", name.title() if name.islower() else name),))
    for pattern, change in _PHRASES:
        if pattern.fullmatch(folded):
            return Order("set", (change,))
    if match := _STYLE.fullmatch(folded):
        changes = {}
        for part in re.split(r",? y |, ", match["how"]):
            how = _HOW.fullmatch(part)
            found = how and next((item for item in _WORDS if item[0].fullmatch(how["word"])), None)
            if not found:
                return None  # «Habla más alto» or a longer request: it is for the chat.
            changes[found[1]] = found[3] if how["less"] else found[2]
        return Order("set", tuple(changes.items()))
    return None


def obey(order: Order) -> str | None:
    """Apply an order and say how it is now. None when the chat may know better."""
    now = load()
    if order.action == "who":
        return f"Te llamo {now.name}." if now.name else None
    if order.action == "list":
        names = ", ".join(label for key, (label, _) in TRAITS["character"][1].items() if key != "kore")
        return f"Puedo hablar como: {names}.\n\nDi «sé tsundere», «sé más tsundere» o «deja el personaje»."
    if order.action == "show":
        return f"Así hablo ahora:\n{now.describe()}\n\nPuedes decir «sé más breve», «háblame de usted», " \
               "«llámame Ana», «sé tsundere» o «reinicia tu personalidad»."
    changes = dict(order.changes)
    if order.action in ("more", "less"):
        if now.character == changes["character"]:
            step = _LEVELS.index(now.intensity) + (1 if order.action == "more" else -1)
            changes["intensity"] = _LEVELS[max(0, min(step, 2))]
        elif order.action == "less":
            changes = {}  # It was not that character: there is nothing to lower.
    new = Personality() if order.action == "reset" else replace(now, **changes)
    if new != now or order.action == "reset":
        save(new)
    if order.action == "reset":
        return f"Volví a mi personalidad inicial:\n{new.describe()}"
    return f"{'Ya era así' if new == now else 'De acuerdo'}. Así hablo ahora:\n{new.describe()}\n\n" \
           "Para volver al inicio di «reinicia tu personalidad»."
