"""Local reminders and alarms: Spanish dates, private storage and repetition."""
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .catalog import normalize
from .providers import ProviderError
from .storage import data_path, private_database

MAX_ACTIVE = 200
MAX_TEXT = 500
DAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]
_DAY_KEYS = [normalize(day) for day in DAYS]


def _number_words() -> dict[str, int]:
    words = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece", "catorce", "quince", "dieciseis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiuno", "veintidos", "veintitres", "veinticuatro", "veinticinco", "veintiseis", "veintisiete", "veintiocho", "veintinueve"]
    numbers = {word: i for i, word in enumerate(words)}
    for tens, name in ((30, "treinta"), (40, "cuarenta"), (50, "cincuenta")):
        numbers[name] = tens
        numbers.update({f"{name} y {word}": tens + i for i, word in enumerate(words[1:10], 1)})
    return numbers | {"un": 1, "una": 1, "primero": 1, "veintiun": 21, "treinta y un": 31}


_NUMBERS = _number_words()
_NUM = r"(?:\d{1,3}|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + ")"
_DAY = r"(?:lunes|martes|miercoles|jueves|viernes|sabados?|domingos?)"
_MONTH = "(?:" + "|".join([*MONTHS, "setiembre"]) + ")"
_PERIOD = r"(?:manana|madrugada|tarde|noche)"
_LINK = r"(?:(?:que|de|del|para|el|y) )*"
_UNIT = r"(?:segundos?|minutos?|horas?|dias?|semanas?)"

_RELATIVE = (rf"(?:media hora|(?P<n>{_NUM}) (?P<unit>{_UNIT})"
             rf"(?: y (?:(?P<half>media)|(?P<n2>{_NUM}) minutos?))?)")
# Tried in this order at each end of the sentence, never inside it: the middle is the text.
_PATTERNS = {
    "relative": _LINK + r"(?:en|dentro de) " + _RELATIVE,
    "clock": _LINK + (
        rf"(?:(?:como )?a las? (?P<h>{_NUM})(?:[: ](?P<m>\d\d)| y (?P<plus>media|cuarto|{_NUM})"
        rf"| menos (?P<minus>cuarto|{_NUM}))?(?: en punto)?"
        rf"(?: ?(?P<ap>[ap])\.? ?m| de la (?P<p>{_PERIOD})| del? (?P<noon>mediodia|dia))?"
        r"|al? (?P<named>mediodia|medianoche))"),
    "period": _LINK + rf"(?:(?:por|en) la (?P<p>{_PERIOD})|(?P<today>esta) (?P<p2>{_PERIOD}))",
    "repeat": _LINK + (
        r"(?:(?P<daily>todos los dias|cada dia|diario|diariamente|a diario)"
        r"|(?P<work>de lunes a viernes|lunes a viernes|entre semana)"
        r"|(?P<weekend>(?:todos )?los fines de semana|cada fin de semana)"
        rf"|(?:todos los|cada|los) (?P<days>{_DAY}(?:(?: y)? (?:los )?{_DAY})*))"),
    "date": _LINK + (
        rf"(?:(?P<rel>pasado manana|manana|hoy)|(?:(?:este|proximo) )?(?P<wd>{_DAY})(?: que viene)?"
        rf"|(?:dia )?(?P<d>{_NUM}) de (?P<mon>{_MONTH})(?: del? (?P<y>\d{{4}}))?"
        rf"|dia (?P<dom>{_NUM})|(?P<d2>\d{{1,2}})/(?P<m2>\d{{1,2}})(?:/(?P<y2>\d{{4}}))?)"),
    "unsupported": rf"cada (?:{_NUM} )?(?:segundos?|minutos?|horas?|dias|semanas?|quincena|mes(?:es)?|anos?)",
}
_START = {kind: re.compile(f"(?:{pattern})(?= |$)") for kind, pattern in _PATTERNS.items()}
_END = {kind: re.compile(f"(?:^|(?<= ))(?:{pattern})$") for kind, pattern in _PATTERNS.items()}
_ANYWHERE = {kind: re.compile(f"(?:^|(?<= ))(?:{_PATTERNS[kind]})(?= |$)")
             for kind in ("relative", "clock", "date")}
_TIMER = re.compile(rf"(?:(?:en|dentro de|de|por|para) )?{_RELATIVE}(?= |$)")

_POLITE = (r"(?:(?:oye|hola) )?(?:kore )?(?:por favor )?"
           r"(?:(?:me )?(?:puedes|podrias|quiero que|necesito que) )?(?:por favor )?")
_MAKE = r"(?:me )?(?:pon|ponme|pones|poner|ponerme|crea|creame|crear|agrega|anade|programa|programame|haz|hazme|activa)"
_HEAD = re.compile(
    _POLITE + r"(?:(?P<reminder>recuerdame|recordarme|(?:me )?recuerdes|me recuerdas|"
    + _MAKE + r" (?:un |otro )?recordatorio)|(?P<alarm>despiertame|despertarme|me despiertas|"
    + _MAKE + r" (?:una |otra |un |otro )?(?:alarma|temporizador)))(?= |$)"
)
_HINT = re.compile(r"\d|\b(?:antes|despues|proxim[oa]|fin|semana|mes|ano|navidad|quincena|dia|noche|tarde|madrugada)\b")
_QUESTIONS = {"qué", "cómo", "cuál", "cuáles", "cuándo", "dónde", "quién", "cuánto", "cuánta"}


class ReminderError(ProviderError):
    def __init__(self, message: str):
        super().__init__("reminder_error", message)


@dataclass(frozen=True)
class Draft:
    kind: str
    text: str
    due: int  # Epoch seconds.
    repeat: str = ""  # Weekdays as digits, Monday is 0.
    at: str = ""  # Local wall time of a repetition.
    assumed: bool = False  # The user did not say a. m. or p. m.

    def when(self, now: float | None = None) -> str:
        moment = f"el {spoken(self.due, now)}"
        return f"{repetition(self.repeat)}; la próxima, {moment}" if self.repeat else moment

    def describe(self) -> tuple[str, str]:
        alarm = self.kind == "alarm"
        return f"¿Creo {'esta alarma' if alarm else 'este recordatorio'}?", f"{self.text}\n\nTe avisaré {self.when()}"


class MissingTime(Exception):
    """The request is clear but says no usable time."""
    def __init__(self, kind: str, text: str, unclear: bool = False):
        super().__init__(text)
        self.kind = kind
        self.text = text
        self.unclear = unclear


class Words:
    """The same sentence twice: original for the text, normalized for matching."""
    def __init__(self, message: str):
        pairs = []
        for word in message.split():
            clean = normalize(word).strip("¿?¡!.,;:«»\"'()")
            if clean and " " not in clean:
                pairs.append((word, clean))
        self.pairs = pairs

    @property
    def plain(self) -> str:
        return " ".join(clean for _, clean in self.pairs)

    def text(self) -> str:
        text = " ".join(word for word, _ in self.pairs).strip(" ,;:.")
        return text if "¿" in text else text.rstrip(" ?")  # The question was to Kore.

    def drop(self, match: re.Match) -> None:
        count = len(match[0].split())
        self.pairs = self.pairs[count:] if match.start() == 0 else self.pairs[:-count]


def _number(value: str) -> int:
    return int(value) if value.isdigit() else _NUMBERS[value]


def _extract(words: Words, *, timer: bool = False) -> dict[str, re.Match]:
    found: dict[str, re.Match] = {}
    if timer and (match := _TIMER.match(words.plain)):
        found["relative"] = match
        words.drop(match)
    for patterns in (_START, _END):
        progress = True
        while progress:
            progress = False
            for kind, pattern in patterns.items():
                if kind in found or not (match := pattern.search(words.plain) if patterns is _END
                                         else pattern.match(words.plain)):
                    continue
                found[kind] = match
                words.drop(match)
                progress = True
                break
    if not found.keys() & {"clock", "relative"}:
        # «tengo cita mañana a las 5 con Ana»: use the time and keep the sentence whole.
        for kind, pattern in _ANYWHERE.items():
            if kind not in found and (match := pattern.search(words.plain)):
                found[kind] = match
    return found


def _local(day: date, hour: int, minute: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute).astimezone()


def _clock(found, kind: str) -> tuple[int, int, bool, bool]:
    """Hour, minute, whether a. m./p. m. is unknown and whether it belongs to the next day."""
    match = found["clock"]
    if match["named"]:
        return (12, 0, False, False) if match["named"] == "mediodia" else (0, 0, False, True)
    hour = _number(match["h"])
    minute = 0
    if match["m"]:
        minute = int(match["m"])
    elif match["plus"]:
        minute = {"media": 30, "cuarto": 15}.get(match["plus"]) or _number(match["plus"])
    minus = {"cuarto": 15}.get(match["minus"]) or _number(match["minus"]) if match["minus"] else 0
    if hour > 23 or minute > 59 or minus > 59:
        raise ReminderError("Esa hora no es válida. Usa, por ejemplo, «a las 5:30 pm».")
    period = match["p"]
    if not period and not match["ap"] and "period" in found:
        period = found["period"]["p"] or found["period"]["p2"]
    midnight = False
    unknown = False
    if hour > 12 or hour == 0 or match["h"].startswith("0"):
        pass  # Already a 24 hour time.
    elif match["ap"]:
        hour = hour % 12 + (12 if match["ap"] == "p" else 0)
    elif match["noon"] or period == "tarde":
        hour = hour % 12 + 12
    elif period == "noche":
        midnight = hour == 12
        hour = 0 if midnight else hour if hour < 6 else hour + 12
    elif period == "madrugada":
        hour %= 12
    elif not period:
        unknown = True
    if minus:
        total = (hour * 60 + minute - minus) % 1440
        midnight = midnight and total < 720
        hour, minute = divmod(total, 60)
    return hour, minute, unknown, midnight


def _date(match, today: date) -> tuple[date, bool]:
    """The day and whether it was only a weekday, which can roll one week."""
    try:
        if match["rel"]:
            return today + timedelta(days={"hoy": 0, "manana": 1, "pasado manana": 2}[match["rel"]]), False
        if match["wd"]:
            index = _weekday(match["wd"])
            return today + timedelta(days=(index - today.weekday()) % 7), True
        if match["dom"]:
            number = _number(match["dom"])
            year, month = today.year, today.month
            for _ in range(12):
                try:
                    if (day := date(year, month, number)) >= today:
                        return day, False
                except ValueError:
                    if not 1 <= number <= 31:
                        raise
                year, month = (year + 1, 1) if month == 12 else (year, month + 1)
            raise ValueError
        if match["mon"]:
            number, year = _number(match["d"]), match["y"]
            names = [*MONTHS]
            month = 9 if match["mon"] == "setiembre" else names.index(match["mon"]) + 1
        else:
            number, month, year = int(match["d2"]), int(match["m2"]), match["y2"]
        if year:
            return date(int(year), month, number), False
        for candidate in range(today.year, today.year + 9):  # Next February 29 included.
            try:
                if (day := date(candidate, month, number)) >= today:
                    return day, False
            except ValueError:
                continue
    except (ValueError, KeyError) as exc:
        raise ReminderError("Esa fecha no existe. Revisa el día y el mes.") from exc
    raise ReminderError("Esa fecha no existe. Revisa el día y el mes.")


def _weekday(name: str) -> int:
    return _DAY_KEYS.index(name if name in _DAY_KEYS else name.removesuffix("s"))


def _repeat(match) -> str:
    if match["daily"]:
        return "0123456"
    if match["work"]:
        return "01234"
    if match["weekend"]:
        return "56"
    return "".join(sorted({str(_weekday(day)) for day in re.findall(_DAY, match["days"])}))


def next_repetition(repeat: str, at: str, after: float, start: date | None = None) -> int:
    hour, minute = map(int, at.split(":"))
    today = datetime.fromtimestamp(after).date()
    first = max(today, start) if start else today
    for offset in range(9):
        day = first + timedelta(days=offset)
        due = int(_local(day, hour, minute).timestamp())
        if str(day.weekday()) in repeat and due > after:
            return due
    raise ReminderError("No pude calcular la siguiente repetición.")


def _schedule(found, kind: str, now: float) -> tuple[int, str, str, bool]:
    today = datetime.fromtimestamp(now).date()
    relative = found.get("relative")
    if relative and (not relative["unit"] or relative["unit"][0] in "smh"
                     and not relative["unit"].startswith("semana")):
        if not relative["unit"]:
            seconds = 1800
        else:
            scale = {"s": 1, "m": 60, "h": 3600}[relative["unit"][0]]
            seconds = _number(relative["n"]) * scale + (scale // 2 if relative["half"] else 0)
            seconds += _number(relative["n2"]) * 60 if relative["n2"] else 0
        if not seconds:
            raise ReminderError("Indica un tiempo mayor que cero.")
        return int(now + seconds), "", "", False
    if relative:
        days = _number(relative["n"]) * (7 if relative["unit"].startswith("semana") else 1)
        day, rolls = today + timedelta(days=days), False
        if "clock" not in found:
            moment = datetime.fromtimestamp(now)
            return int(_local(day, moment.hour, moment.minute).timestamp()), "", "", False
    elif "date" in found:
        day, rolls = _date(found["date"], today)
    elif "period" in found and found["period"]["today"]:
        day, rolls = today, False
    else:
        day, rolls = None, False
    hour, minute, unknown, midnight = _clock(found, kind)

    if "repeat" in found:
        if unknown:
            hour = _usual_hour(hour, kind)
        at = f"{hour:02}:{minute:02}"
        repeat = _repeat(found["repeat"])
        return next_repetition(repeat, at, now, day), repeat, at, unknown

    hours = [hour % 12, hour % 12 + 12] if unknown else [hour]
    if day is None:
        options = [_local(today + timedelta(days=offset), h, minute).timestamp()
                   for offset in (0, 1, 2) for h in hours]
        return int(min(due for due in options if due > now)), "", "", unknown
    if midnight:
        day += timedelta(days=1)
    if unknown and day > today:
        hours = [_usual_hour(hour, kind)]
    options = [_local(day, h, minute).timestamp() for h in hours]
    due = next((due for due in options if due > now), None)
    if due is None and rolls:
        due = _local(day + timedelta(days=7), _usual_hour(hour, kind) if unknown else hour, minute).timestamp()
    if due is None:
        raise ReminderError("Esa hora ya pasó. Indica una fecha u hora futura.")
    return int(due), "", "", unknown


def _usual_hour(hour: int, kind: str) -> int:
    """Without a. m./p. m. on another day: 5 is an afternoon errand, but a morning alarm."""
    return hour + 12 if hour < 7 and kind == "reminder" else hour


def parse(message: str, now: float | None = None) -> Draft | None:
    """None: not a reminder. MissingTime: ask. Otherwise a draft ready to store."""
    now = time.time() if now is None else now
    words = Words(message)
    head = _HEAD.match(words.plain)
    if not head:
        return None
    kind = "alarm" if head["alarm"] else "reminder"
    words.drop(head)
    if words.pairs and words.pairs[0][0].strip("¿").casefold() in _QUESTIONS:
        return None  # «Recuérdame qué dijiste» belongs to the chat.
    found = _extract(words, timer=kind == "alarm")
    if "unsupported" in found:
        raise ReminderError("Puedo repetir todos los días, de lunes a viernes o ciertos días de la semana. "
                            "Ejemplo: «recuérdame cada lunes a las 9 am sacar la basura».")
    if words.pairs and words.pairs[0][1] in {"que", "de", "para"}:
        words.pairs = words.pairs[1:]
    text = words.text()
    if len(text) > MAX_TEXT:
        raise ReminderError(f"El texto del recordatorio admite hasta {MAX_TEXT} caracteres.")
    if not found.keys() & {"clock", "relative"}:
        unclear = not found and bool(_HINT.search(words.plain))
        raise MissingTime(kind, text, unclear)
    due, repeat, at, assumed = _schedule(found, kind, now)
    return Draft(kind, text or ("Alarma" if kind == "alarm" else "Recordatorio"), due, repeat, at, assumed)


def parse_answer(pending: str, message: str, now: float | None = None) -> Draft | None:
    """Complete «¿A qué hora?» only when the whole reply is a time."""
    if re.match(rf"{_NUM}(?:$|[: ]| ?[ap])", Words(message).plain):
        message = "a las " + message.lstrip(" ¿¡")
    words = Words(message)
    found = _extract(words)
    if words.pairs or not found:
        return None
    try:
        return parse(f"{pending} {message}", now)
    except MissingTime:
        return None


def planner_prompt(now: float) -> str:
    moment = datetime.fromtimestamp(now)
    return (
        f"Ahora es {DAYS[moment.weekday()]} {moment:%Y-%m-%dT%H:%M}, hora local. El usuario pide un recordatorio. "
        'Devuelve solo un objeto JSON {"due":"AAAA-MM-DDTHH:MM","text":"qué recordar"}. '
        "Usa null en due si no indicó fecha u hora suficiente. No inventes una hora."
    )


def parse_plan(reply: str, kind: str, now: float) -> Draft | None:
    text = reply.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        plan = json.loads(text)
        return make(kind, str(plan["text"]), plan["due"], now)
    except (ValueError, KeyError, TypeError):
        return None


def make(kind: str, text: str, when, now: float, days: tuple[str, ...] = ()) -> Draft | None:
    """Validate a date proposed by a model: local, future and not absurdly far. With days, it is the first repetition."""
    words = " ".join(text.split())
    try:
        due = datetime.fromisoformat(when)
        if due.tzinfo is not None or not words or len(words) > MAX_TEXT:
            return None
        stamp = int(due.astimezone().timestamp())
        if days and stamp < now + 5 * 366 * 86400:
            repeat = "".join(sorted({str(_weekday(normalize(day))) for day in days}))
            at = f"{due:%H:%M}"
            return Draft(kind, words, next_repetition(repeat, at, now, due.date()), repeat, at)
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    if not now < stamp < now + 5 * 366 * 86400:
        return None
    return Draft(kind, words, stamp)


def spoken(due: float, now: float | None = None) -> str:
    moment = datetime.fromtimestamp(due)
    current = datetime.fromtimestamp(time.time() if now is None else now)
    year = f" de {moment.year}" if moment.year != current.year else ""
    clock = f"{moment.hour % 12 or 12}:{moment:%M} {'a. m.' if moment.hour < 12 else 'p. m.'}"
    return f"{DAYS[moment.weekday()]} {moment.day} de {MONTHS[moment.month - 1]}{year}, {clock}"


def repetition(repeat: str) -> str:
    if repeat == "0123456":
        return "todos los días"
    if repeat == "01234":
        return "de lunes a viernes"
    names = [DAYS[int(day)] for day in repeat]
    return "cada " + (", ".join(names[:-1]) + " y " if names[1:] else "") + names[-1]


# Storage. Rows stay after firing for a while so that they can be snoozed.
_SCHEMA = """
    CREATE TABLE IF NOT EXISTS reminders (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, due INTEGER NOT NULL,
        repeat TEXT NOT NULL, at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
    );
"""


@contextmanager
def _database():
    try:
        with private_database(data_path("assistant.sqlite3"), _SCHEMA) as db:
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise ReminderError("No se pudieron leer o guardar los recordatorios.") from exc


def add(draft: Draft) -> int:
    with _database() as db:
        if db.execute("SELECT count(*) FROM reminders WHERE active").fetchone()[0] >= MAX_ACTIVE:
            raise ReminderError(f"Ya hay {MAX_ACTIVE} recordatorios pendientes. Borra alguno primero.")
        return db.execute(
            "INSERT INTO reminders (kind, text, due, repeat, at) VALUES (?, ?, ?, ?, ?)",
            (draft.kind, draft.text, draft.due, draft.repeat, draft.at),
        ).lastrowid


def pending(kind: str | None = None) -> list[dict]:
    with _database() as db:
        rows = db.execute("SELECT * FROM reminders WHERE active ORDER BY due, id").fetchall()
    return [dict(row) for row in rows if kind in (None, row["kind"])]


def any_created() -> bool:
    with _database() as db:
        return db.execute("SELECT 1 FROM reminders").fetchone() is not None


def remove(number: int) -> None:
    with _database() as db:
        db.execute("DELETE FROM reminders WHERE id=?", (number,))


def mark_fired(row: dict, now: float) -> None:
    """Advance a repetition past every missed turn, or retire a single reminder."""
    with _database() as db:
        if row["repeat"]:
            db.execute("UPDATE reminders SET due=? WHERE id=?",
                       (next_repetition(row["repeat"], row["at"], now), row["id"]))
        else:
            db.execute("UPDATE reminders SET active=0 WHERE id=?", (row["id"],))
        db.execute("DELETE FROM reminders WHERE NOT active AND due<?", (now - 7 * 86400,))
