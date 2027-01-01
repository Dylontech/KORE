"""Chat commands of the personal assistant. Replies are display-only, never model context."""
import asyncio
import re
from dataclasses import replace

from . import agents, deadlines, mail, memory, personality, reminders
from .config import API_TIMEOUT
from .initiative import Initiative
from .providers import ExternalProvider, ProviderError, RoutedProvider
from .reminders import MissingTime, ReminderError, Words, repetition, spoken
from .scheduler import SNOOZE, Scheduler
from .whatsapp import Bridge, SendMessage
from .whatsapp_commands import Commands, Compose
from .whatsapp_notices import Notices
from .whatsapp_voice import Conversations
from .whatsapp_window import Windows

_KIND = r"(?P<kind>recordatorios?|alarmas?)"
_LIST = re.compile(rf"(?:(?:cuales son|muestra(?:me)?|lista|dime|ver|que|tengo) )*(?:mis )?{_KIND}(?: (?:tengo|pendientes|hay))*")
_REMOVE = re.compile(rf"(?:borra|elimina|quita|cancela|olvida) (?:el |la |mi )?{_KIND}(?: (?:numero )?(?P<n>\d+))?")
_STOP = re.compile(r"(?:deten|para|apaga|calla|silencia|quita|cancela) (?:la |esa |esta )?alarma|ya desperte")
_SNOOZE = re.compile(rf"(?:pospon(?:er|lo|la)?|aplaza(?:lo|la)?)(?: (?:la |el )?(?:alarma|recordatorio))?"
                     rf"(?: (?P<n>{reminders._NUM}) (?:minutos?|min))?")
_MAIL = r"(?:correos?(?: electronicos?)?|emails?|mails?)"
_SHOW = r"(?:(?:muestra(?:me)?|lista|dime|revisa|checa|ver|cuales son|que) )?"
_MAIL_NEW = re.compile(
    rf"(?:tengo|hay|me llego|llego|llegaron) (?:algun |algunos |un )?{_MAIL}(?: nuevos?| sin leer)?"
    rf"|{_SHOW}(?:mis |los |el )?{_MAIL} (?:nuevos?|sin leer)(?: tengo| hay)?|(?:revisa|checa) (?:mi|el) {_MAIL}")
_MAIL_LIST = re.compile(rf"{_SHOW}mis (?:ultimos )?{_MAIL}")
_MAIL_FIND = re.compile(rf"(?:busca(?:me)?|encuentra|muestra(?:me)?) (?:mis |los |el |un )?{_MAIL} (?P<by>de|sobre|con) (?=.)")
_MAIL_READ = re.compile(rf"(?:lee(?:me)?|abre|muestra(?:me)?|que dice) (?:el )?{_MAIL} (?:numero )?(?P<n>\d{{1,2}})")
_MAIL_ANALYZE = re.compile(
    rf"(?:resume(?:me)?|analiza(?:me)?|explica(?:me)?) (?:mis |los |el |mi )?(?:ultimos )?{_MAIL}"
    rf"(?: (?P<new>nuevos?|sin leer)| (?:numero )?(?P<n>\d{{1,2}}))?"
    rf"|(?:que|cuales|hay|tengo) (?:algun )?{_MAIL}(?: \w+)? (?:son |mas )*(?:importantes?|urgentes?)")
_MAIL_NUMBER = re.compile(rf"(?:(?:leer|revisar|responder|contestar) )?(?:el |al )?{_MAIL} (?:numero )?(?P<n>\d{{1,2}})")
_SUGGESTED = re.compile(r"(?:crea|guarda|agrega|anade) (?:el )?recordatorio (?:numero )?(?P<n>\d)")
_DEADLINES = re.compile(r"(?:(?:cuales son|muestra(?:me)?|lista|dime|ver|que|tengo) )*(?:mis )?vencimientos"
                        r"(?: (?:tengo|pendientes|cercanos|hay))*")
_SOLVED = re.compile(r"(?:borra|elimina|quita|olvida) (?:el )?vencimiento (?:numero )?(?P<n>\d+)")
_QUIET = re.compile(r"(?:hoy )?no me (?:sugieras|preguntes|molestes)(?: nada| mas)*(?: por)?(?: hoy)?")
_SWITCH = re.compile(r"(?:(?P<on>activa|enciende)|desactiva|apaga|quita) (?:las |tus )?sugerencias")
_CANCEL = {"cancelar", "cancela", "no", "olvidalo", "nada"}
_KEPT = "Tus chats guardados conservan su texto, y lo que ya recibió la API no se puede retirar."
_SHOWN = 30


class Assistant:
    def __init__(self, provider, scheduler: Scheduler | None = None):
        self.provider = provider
        self.scheduler = scheduler or Scheduler()
        self.watcher = mail.Watcher(self.scheduler)
        self.initiative = Initiative(self)
        self.agents = agents.Runner(self.scheduler.announce)
        self.whatsapp = Bridge(self.scheduler)
        self.windows = Windows(self.whatsapp)
        self.voice = Conversations(self.whatsapp, self.initiative.silenced, self.open_whatsapp)
        self.notices = Notices(self.scheduler, self.open_whatsapp, self.windows.watching)
        self.notices.tell, self.notices.hush = self.voice.add, self.voice.drop
        self.whatsapp.arrived, self.whatsapp.elsewhere = self.notices.add, self.notices.elsewhere
        self.messaging = Commands(provider, self.whatsapp)

    async def open_whatsapp(self, chat: str, name: str) -> None:
        self.notices.drop(chat)
        await self.windows.start(chat, name)

    async def handle(self, memo: dict, message: str, *, voice: bool = False) -> str | SendMessage | Compose | None:
        """Reply to a personal command, or None to let the chat continue. memo is per session.

        A message to send is only a proposal: the caller must ask for permission."""
        waiting = memo.pop("reminder", None)
        asked = memo.pop("whatsapp_ask", None)  # Any other message drops the question.
        writing = memo.pop("whatsapp_text", None)
        forgetting = memo.pop("forget", None)
        plain = re.sub(r"^(?:oye )?kore (?=.)", "", Words(message).plain)
        if writing:  # The whole message is the text, even if it looks like an order.
            return "De acuerdo, no envié nada." if plain in {"cancelar", "cancela"} \
                else SendMessage(writing, message.strip())
        if waiting:
            if plain in _CANCEL:
                return "De acuerdo, no creé el recordatorio."
            if draft := reminders.parse_answer(waiting, message, self.scheduler.clock()):
                return await self._create(draft)
        if forgetting and not voice and plain in {"si", "si borralos", "confirmo"}:
            count = await asyncio.to_thread(memory.delete_many, *forgetting)
            return f"Borré {count} {'recuerdo' if count == 1 else 'recuerdos'}. {_KEPT}"
        if forgetting and plain in _CANCEL:
            return "De acuerdo, no borré ningún recuerdo."
        if (order := memory.parse(message)) and (reply := await self._memory(memo, order, voice)) is not None:
            return reply
        if (order := personality.parse(message)) and (reply := await self._personality(order)) is not None:
            return reply
        if match := _STOP.fullmatch(plain):
            if stopped := await self.scheduler.stop():
                return f"Alarma detenida: {stopped[-1]['text']}."
            if not plain.startswith(("quita", "cancela")):
                return "No hay ninguna alarma sonando. Consulta «mis alarmas» para borrar una."
        if match := _SNOOZE.fullmatch(plain):
            minutes = reminders._number(match["n"]) if match["n"] else SNOOZE
            if not minutes:
                raise ReminderError("Indica al menos un minuto.")
            done = await self.scheduler.snooze_last(minutes)
            if not done:
                return "No hay ningún aviso reciente que posponer."
            return f"Pospuesto: {done[0]['text']}. Te aviso el {spoken(done[1], self.scheduler.clock())}"
        if match := _LIST.fullmatch(plain):
            return await self._list("alarm" if match["kind"].startswith("alarma") else "reminder")
        if match := _REMOVE.fullmatch(plain):
            return await self._remove("alarm" if match["kind"].startswith("alarma") else "reminder", match["n"])
        if match := _SUGGESTED.fullmatch(plain):
            return await self._accept(memo, int(match["n"]))
        if (reply := await self._suggestions(plain)) is not None:
            return reply
        if (reply := await self._mail(memo, message, plain)) is not None:
            return reply
        if (reply := await self.messaging.handle(
                memo, message, plain, asked, aloud=voice and self.voice.available())) is not None:
            return reply
        try:
            draft = reminders.parse(message, self.scheduler.clock())
        except MissingTime as exc:
            draft = await self._plan(message, exc.kind) if exc.unclear else None
            if draft is None:
                memo["reminder"] = message
                what = f"«{exc.text}»" if exc.text else "la alarma" if exc.kind == "alarm" else "el recordatorio"
                return f"¿Para cuándo pongo {what}? Dime la fecha y la hora, por ejemplo «mañana a las 5 pm»."
        if draft is None:
            return None
        if match := _MAIL_NUMBER.fullmatch(Words(draft.text).plain):
            chosen = self._chosen(memo, int(match["n"]))
            draft = replace(draft, text=f"Correo de {chosen.sender}: {chosen.subject}")
        return await self._create(draft)

    async def _memory(self, memo: dict, order: memory.Order, voice: bool) -> str | None:
        """None when it was said to the chat: «qué sabes de Python»."""
        action, text = order.action, order.text
        if action == "add":
            saved, new, akin = await asyncio.to_thread(
                memory.add, text, order.project or None, "voz" if voice else "texto")
            if not new:
                return f"Ya lo recordaba:\n{saved.line()}"
            reply = f"Lo recordaré:\n{saved.line()}"
            if akin:
                reply += "\n\nTambién recuerdo:\n" + "\n".join(item.line() for item in akin[:5]) \
                    + f"\nSi ya no es así, envía «olvida el recuerdo {akin[0].id}»."
            if memory.timed(text):
                reply += "\n\nNo te avisaré a esa hora. Para eso di «recuérdame…»."
            return reply
        if action == "edit":
            if not text:
                return f"Dime el texto nuevo, por ejemplo «corrige el recuerdo {order.number}: Ana es mi prima»."
            saved = await asyncio.to_thread(memory.edit, order.number, text)
            return f"Corregido:\n{saved.line()}\n\n{_KEPT}"
        if action == "delete":
            return f"Olvidé «{(await asyncio.to_thread(memory.delete, order.number)).text}». {_KEPT}"
        if action == "delete_text":
            found = await asyncio.to_thread(memory.exact, text)
            if len(found) == 1:
                return f"Olvidé «{(await asyncio.to_thread(memory.delete, found[0].id)).text}». {_KEPT}"
            return self._memories("¿Cuál de estos olvido?", found, True) if found else None
        if action in {"delete_all", "delete_project"}:
            project = None
            found = await asyncio.to_thread(memory.items)
            if action == "delete_project":
                found = await asyncio.to_thread(memory.of_project, text)
                project = found[0].project if found else text
            if not found:
                return f"No tengo recuerdos del proyecto {project}." if project else "No tengo recuerdos guardados."
            if voice:  # It does not identify who speaks.
                return "Para borrar varios recuerdos a la vez, escríbelo o usa la ventana Memoria del panel."
            memo["forget"] = (project,)
            what = f"los {len(found)} recuerdos" if len(found) > 1 else "el único recuerdo"
            return f"¿Borro {what}{f' del proyecto {project}' if project else ' que tengo'}? Responde «sí» o «no»."
        if action == "list":
            found = await asyncio.to_thread(memory.items)
            return self._memories("Esto es lo que recuerdo:", found) if found else \
                "No tengo recuerdos guardados. Dime, por ejemplo, «recuerda que Ana es mi hermana»."
        if action == "project":
            found = await asyncio.to_thread(memory.of_project, text)
            return self._memories(f"Del proyecto {found[0].project} recuerdo:", found) if found else \
                f"No tengo recuerdos del proyecto {text}."
        if action == "who":
            _, names = await asyncio.to_thread(memory.called, ["mi", *text.split()])
            return f"Me dijiste que {'es' if len(names) == 1 else 'son'} {' y '.join(names)}." if names else None
        found = await asyncio.to_thread(memory.about, text)
        if action == "know":  # Only what was saved about somebody or a project, not any topic.
            key = reminders.normalize(text)
            if not any(key in {reminders.normalize(item.subject), reminders.normalize(item.project)} for item in found):
                return None
        if found:
            return self._memories(f"Sobre {text} recuerdo:", found)
        return f"No tengo recuerdos sobre {text}." if action == "about" else None

    @staticmethod
    async def _personality(order: personality.Order) -> str | None:
        try:
            return await asyncio.to_thread(personality.obey, order)
        except OSError as exc:
            raise ProviderError("save_failed", "No pude guardar mi personalidad.") from exc

    @staticmethod
    def _memories(title: str, found: list[memory.Memory], choosing: bool = False) -> str:
        lines = "\n".join(item.line() for item in found[:_SHOWN])
        more = f"\n… y {len(found) - _SHOWN} más en la ventana Memoria del panel." if len(found) > _SHOWN else ""
        number = found[0].id
        return f"{title}\n{lines}{more}\n\nPuedes decir «olvida el recuerdo {number}»" \
            + ("." if choosing else f" o «corrige el recuerdo {number}: …».")

    async def _suggestions(self, plain: str) -> str | None:
        today = self.initiative.today()
        if _DEADLINES.fullmatch(plain):
            rows = await asyncio.to_thread(deadlines.pending, today)
            if not rows:
                return "No tengo vencimientos pendientes de tus correos."
            lines = [f"{row['id']}. {row['sender']}: {deadlines.spoken(row, today)} · {row['subject']}" for row in rows]
            return "\n".join(lines) + f"\n\nPara quitar uno, envía «borra el vencimiento {rows[0]['id']}»."
        if match := _SOLVED.fullmatch(plain):
            if not any(row["id"] == int(match["n"]) for row in deadlines.pending(today)):
                return "No encontré ese vencimiento. Consulta «mis vencimientos»."
            await asyncio.to_thread(deadlines.solve, int(match["n"]))
            return "Listo, no volveré a avisarte de ese vencimiento."
        if _QUIET.fullmatch(plain):
            self.initiative.silence()
            return "De acuerdo, hoy no haré más sugerencias. Tus recordatorios y alarmas siguen activos."
        if match := _SWITCH.fullmatch(plain):
            try:
                self.initiative.configure(replace(self.initiative.settings, enabled=bool(match["on"])))
            except OSError as exc:
                raise ProviderError("save_failed", "No pude guardar las sugerencias.") from exc
            return "Sugerencias activadas. Elige cuáles en ⚙ → Iniciativa." if match["on"] else "Sugerencias desactivadas."
        return None

    async def _mail(self, memo: dict, message: str, plain: str) -> str | None:
        if match := _MAIL_ANALYZE.fullmatch(plain):
            return await self._analyze(memo, message, match)
        if match := _MAIL_READ.fullmatch(plain):
            chosen = self._chosen(memo, int(match["n"]))
            found = await asyncio.to_thread(mail.read, memo["mail"][0], [chosen.uid])
            if not found:
                raise mail.MailError("Ese correo ya no está en la bandeja de entrada.")
            return f"{found[0].line()}\n\n{found[0].body or '(Sin texto legible.)'}"
        about = None
        if match := _MAIL_FIND.match(plain):
            words = Words(message)
            while words.pairs[0][1] in {"oye", "kore"}:
                words.pairs = words.pairs[1:]
            words.drop(match)
            about = ("FROM" if match["by"] == "de" else "TEXT", words.text())
        unread = bool(_MAIL_NEW.fullmatch(plain))
        if not about and not unread and not _MAIL_LIST.fullmatch(plain):
            return None
        total, found = await self._fetch(memo, unread=unread, about=about)
        if not found:
            return "No encontré correos con esa búsqueda." if about else "No tienes correos sin leer." if unread \
                else "La bandeja de entrada está vacía."
        title = "Resultados" if about else "Correos sin leer" if unread else "Últimos correos"
        shown = f" (los {len(found)} más recientes de {total})" if total > len(found) else ""
        lines = "\n".join(f"{i}. {item.line()}" for i, item in enumerate(found, 1))
        return f"{title}{shown}:\n{lines}\n\nPuedes decir «lee el correo 1» o «resume el correo 1»."

    async def _fetch(self, memo: dict, **query):
        validity, total, found = await asyncio.to_thread(lambda: mail.latest(**query))
        memo["mail"] = (validity, found)  # The numbers the user can see.
        return total, found

    @staticmethod
    def _chosen(memo: dict, number: int) -> mail.Message:
        found = memo.get("mail", (0, []))[1]
        if not 1 <= number <= len(found):
            raise mail.MailError("No sé cuál es ese correo. Envía primero «mis correos» y usa su número.")
        return found[number - 1]

    async def _analyze(self, memo: dict, message: str, match) -> str:
        if not isinstance(self.provider, RoutedProvider):
            raise ProviderError("external_not_configured", "Configura una API en ⚙ para analizar correos.")
        api = self.provider.require_external()
        if match["n"]:
            numbers = [int(match["n"])]
            self._chosen(memo, numbers[0])
        else:
            unread = bool(match["new"]) or "importante" in message.casefold() or "urgente" in message.casefold()
            _, found = await self._fetch(memo, unread=unread)
            if not found:
                return "No tienes correos sin leer." if unread else "La bandeja de entrada está vacía."
            numbers = list(range(1, len(found) + 1))
        validity, listed = memo["mail"]
        by_uid = {listed[n - 1].uid: n for n in numbers}
        items = await asyncio.to_thread(mail.read, validity, list(by_uid))
        if not items:
            raise mail.MailError("Esos correos ya no están en la bandeja de entrada.")
        # A separate call without history. Its reply never reaches the file or command parsers.
        try:
            async with asyncio.timeout(min(API_TIMEOUT, 90)):
                reply, _ = await api.complete(
                    mail.analysis_turn(message, [(by_uid[item.uid], item) for item in items]),
                    prompt=mail.ANALYSIS_PROMPT + personality.load().prompt())
        except TimeoutError as exc:
            raise ProviderError("timeout", "La API tardó demasiado en analizar los correos.") from exc
        answer, suggested = mail.parse_analysis(reply)
        now = self.scheduler.clock()
        drafts = [draft for item in suggested if isinstance(item, dict) and (draft := reminders.make(
            "reminder", mail.clean(str(item.get("text") or ""), 200), item.get("due"), now))]
        memo["suggested"] = drafts
        if len(items) > 1:
            answer += "\n\nCorreos:\n" + "\n".join(f"{by_uid[item.uid]}. {item.line()}" for item in items)
        if drafts:
            answer += "\n\nRecordatorios sugeridos (no creados):\n" + "\n".join(
                f"{i}. {draft.text} · {spoken(draft.due, now)}" for i, draft in enumerate(drafts, 1))
            answer += "\nPara guardar uno, envía «crea el recordatorio 1»."
        return f"{answer}\n\nEnvié {len(items)} {'correo' if len(items) == 1 else 'correos'} a {api.name}."

    async def _accept(self, memo: dict, number: int) -> str:
        drafts = memo.get("suggested", [])
        if not 1 <= number <= len(drafts):
            return "No hay una sugerencia con ese número. Pide primero «resume mis correos nuevos»."
        draft = drafts[number - 1]
        if draft is None:
            return "Ese recordatorio ya está creado."
        if draft.due <= self.scheduler.clock():
            raise ReminderError("La fecha de esa sugerencia ya pasó.")
        reply = await self._create(draft)
        drafts[number - 1] = None
        return reply

    async def _plan(self, message: str, kind: str):
        """Only a date the local rules did not understand reaches the configured API."""
        api = getattr(self.provider, "external", None)
        if not isinstance(api, ExternalProvider):
            return None
        now = self.scheduler.clock()
        try:
            async with asyncio.timeout(30):
                reply, _ = await api.complete([{"role": "user", "content": message}],
                                              prompt=reminders.planner_prompt(now))
        except (ProviderError, TimeoutError):
            return None
        return reminders.parse_plan(reply, kind, now)

    async def _create(self, draft: reminders.Draft) -> str:
        number = await asyncio.to_thread(reminders.add, draft)
        self.scheduler.wake.set()
        alarm = draft.kind == "alarm"
        when = spoken(draft.due, self.scheduler.clock())
        if draft.repeat:
            when = f"{repetition(draft.repeat)}; la próxima, el {when}"
        else:
            when = f"el {when}"
        reply = f"{'Alarma' if alarm else 'Recordatorio'} {number}: {draft.text}\nTe aviso {when}"
        if draft.assumed:
            reply += "\nNo indicaste a. m. o p. m.; si no es esa hora, bórralo y repítelo con ese dato."
        return reply

    async def _list(self, kind: str) -> str:
        rows = await asyncio.to_thread(reminders.pending, kind)
        if not rows:
            return "No tienes alarmas pendientes." if kind == "alarm" else "No tienes recordatorios pendientes."
        now = self.scheduler.clock()
        lines = [f"{row['id']}. {row['text']} · {spoken(row['due'], now)}"
                 + (f" ({repetition(row['repeat'])})" if row["repeat"] else "") for row in rows]
        word = "la alarma" if kind == "alarm" else "el recordatorio"
        return "\n".join(lines) + f"\n\nPara borrar, envía «borra {word} {rows[0]['id']}»."

    async def _remove(self, kind: str, number: str | None) -> str:
        rows = await asyncio.to_thread(reminders.pending, kind)
        if number is None and len(rows) == 1:
            chosen = rows[0]
        else:
            chosen = next((row for row in rows if number and row["id"] == int(number)), None)
        if chosen is None:
            word = "esa alarma" if kind == "alarm" else "ese recordatorio"
            return (f"No encontré {word}.\n\n" if number else "¿Cuál borro?\n\n") + await self._list(kind)
        await asyncio.to_thread(reminders.remove, chosen["id"])
        return f"Borré «{chosen['text']}» del {spoken(chosen['due'], self.scheduler.clock())}"
