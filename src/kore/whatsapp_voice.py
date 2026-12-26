"""Tell new WhatsApp messages aloud and take a dictated answer.

What others write is only read aloud: it never reaches the chat, the AI or the command parsers."""
import asyncio
import json
import os
import re
import sys
import tempfile
from contextlib import suppress
from pathlib import Path

from . import activity, hyprland, whatsapp
from .config import load_speech_output
from .mail import clean
from .notify import run_helper
from .providers import ProviderError
from .whatsapp import Chat, SendMessage, WhatsAppError

# Not «si» too: words that sound the same share the confidence and neither would be accepted.
YES_NO = {
    "sí": "yes", "claro": "yes", "dale": "yes", "sí por favor": "yes",
    "no": "no", "no gracias": "no", "ahora no": "no", "luego": "no", "cancelar": "no", "cancela": "no",
}
# A plain «sí» is easy to hear by mistake, so it does not send.
SEND = {"envíalo": "send", "repetir": "repeat", "repite": "repeat", "cancelar": "no", "cancela": "no", "no": "no"}
READ_LIMIT = 1500
PLAY_LIMIT = 300
PANEL_TRIES = 20  # About a minute.
PANEL_RETRY = 3
DICTATIONS = 3


class Ended(Exception):
    """The conversation cannot go on. The notice stays on screen."""


def _duration(seconds: int) -> str:
    minutes, seconds = divmod(seconds, 60)
    parts = [f"{count} {word}{'' if count == 1 else 's'}" for count, word in ((minutes, "minuto"), (seconds, "segundo"))
             if count]
    return " de " + " y ".join(parts) if parts else ""


def _worker() -> list[str]:
    return [sys.executable, "-m", "kore.korectl", "converse"]


async def _panel(session: dict[str, str], seconds: int) -> str:
    """Ask the panel to release the microphone. Empty when there is no panel."""
    return await run_helper(session, "/usr/bin/qs", "ipc", "--config", "kore", "call", "kore", "hold",
                            str(seconds), limit=5)


class Conversations:
    """One at a time. What arrives meanwhile waits for its turn."""
    def __init__(self, bridge, quiet, command=_worker, panel=_panel):
        self.bridge = bridge
        self.quiet = quiet  # Whether the user asked not to be disturbed today.
        self.command = command
        self.panel = panel
        self.queue: dict[str, list[dict]] = {}
        self.task: asyncio.Task | None = None
        self.process = None
        self.session: dict[str, str] = {}
        self.volume = 0.8
        self.failure = ""

    def add(self, notices: list[dict]) -> None:
        for item in notices:
            self.queue.setdefault(item["chat"], []).append(item)
        if self.queue and (self.task is None or self.task.done()):
            self.task = self.bridge.scheduler.spawn(self._run())

    def stop(self) -> None:
        self.queue.clear()
        if self.task:
            self.task.cancel()

    async def _run(self) -> None:
        held = False
        try:
            self.session = await asyncio.to_thread(activity.session)
            if await asyncio.to_thread(self.quiet) or await asyncio.to_thread(hyprland.fullscreen, self.session):
                return
            self.volume = (await asyncio.to_thread(load_speech_output)).volume
            held = await self._hold()
            if not held:
                return
            self.process = await asyncio.create_subprocess_exec(
                *self.command(), env=os.environ | self.session, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            dictation = (await self._do("check", 40))["dictation"]
            self.failure = ""
            while self.queue:
                chat = next(iter(self.queue))
                await self._talk(self.queue.pop(chat), dictation)
        except Ended as exc:
            self.failure = str(exc)
        except (ProviderError, OSError) as exc:
            self.failure = "No pude hablar de tus mensajes."
            print(f"kore: whatsapp: voz: {type(exc).__name__}", file=sys.stderr, flush=True)
        finally:
            self.queue.clear()
            process, self.process = self.process, None
            if process and process.returncode is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 3)
                except TimeoutError:
                    process.kill()
                    await process.wait()
            if held:
                await self.panel(self.session, 0)
            self.task = None
            self.add([])  # What arrived while closing.

    async def _hold(self) -> bool:
        """The panel may be dictating or speaking. Without a panel nobody else uses the microphone."""
        for _ in range(PANEL_TRIES):
            if await self.panel(self.session, 60) != "busy":
                return True
            await asyncio.sleep(PANEL_RETRY)
        return False

    async def _do(self, action: str, patience: float, **fields) -> dict:
        # It expires by itself if this service dies.
        await self.panel(self.session, int(patience) + 15)
        try:
            self.process.stdin.write((json.dumps({"action": action, **fields}) + "\n").encode())
            await self.process.stdin.drain()
            reply = json.loads(await asyncio.wait_for(self.process.stdout.readline(), patience))
        except TimeoutError as exc:
            raise Ended("La voz tardó demasiado en responder.") from exc
        except (ConnectionError, ValueError) as exc:
            raise Ended("La voz se detuvo.") from exc
        if reply.get("event") != "done":
            raise Ended(reply.get("text", ""))  # A locked session has nothing to report.
        return reply

    async def _say(self, text: str, limit: int = 400) -> None:
        await self._do("say", 150, text=text, volume=self.volume, limit=limit)

    async def _ask(self, question: str, words: dict[str, str], limit: int = 400) -> str:
        """Ask twice at most. Silence and doubt are never an answer."""
        for start in ("", "No te entendí. "):
            await self._say(start + question, limit)
            if answer := (await self._do("choose", 20, words=words))["answer"]:
                return answer
        return ""

    async def _talk(self, notices: list[dict], dictation: bool) -> None:
        chat, ids = notices[0]["chat"], [item["id"] for item in notices]
        found = await asyncio.to_thread(whatsapp.stored, chat, ids)
        if not found:
            return  # Deleted before its turn.
        name = clean(notices[0]["name"], 60)
        # The public name is chosen by the other person: say so before the user trusts it.
        who = name if notices[0]["saved"] else "un número que no tienes guardado" if name.startswith("+") \
            else f"alguien que no tienes guardado y se hace llamar {name}"
        start = who[0].upper() + who[1:]
        if len(found) > 1:
            question = f"{start} te envió {len(found)} mensajes. ¿Quieres oírlos?"
        elif found[0]["media"]:
            question = f"{start} te envió un audio{_duration(found[0]['media']['seconds'])}. ¿Quieres reproducirlo?"
        else:
            question = f"{start} te envió un mensaje. ¿Quieres oírlo?"
        if await self._ask(question, YES_NO) != "yes":
            return
        for item in await asyncio.to_thread(whatsapp.stored, chat, ids):
            await (self._play(item["media"]) if item["media"] else self._read(item["text"]))
        if dictation and self.bridge.state == "open" and await self._ask("¿Quieres responder?", YES_NO) == "yes":
            await self._answer(Chat(chat, name), who)

    async def _read(self, text: str) -> None:
        text = re.sub(r"[\[\]]", "", clean(text, READ_LIMIT, lines=True))
        await self._say(text if re.search(r"\w", text) else "Un mensaje que solo se entiende en pantalla.", READ_LIMIT)

    async def _play(self, media: dict) -> None:
        try:
            data = await self.bridge.audio(media)
        except WhatsAppError as exc:
            await self._say(exc.message)
            return
        folder = Path(os.getenv("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "kore"
        folder.mkdir(mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, prefix="audio-", suffix=".ogg") as file:  # Mode 0600.
            file.write(data)
            file.flush()
            played = (await self._do("play", PLAY_LIMIT, path=file.name, volume=self.volume))["played"]
        if not played:
            await self._say("No pude reproducir ese audio. Escúchalo en tu teléfono.")

    async def _answer(self, chat: Chat, who: str) -> None:
        for _ in range(DICTATIONS):
            await self._say("Dime tu mensaje.")
            text = (await self._do("dictate", 40))["text"].strip()
            if not text:
                await self._say("No te escuché.")
                continue
            message = SendMessage(chat, text)
            answer = await self._ask(f"Para {who}: «{text}». Di envíalo, repetir o cancelar.", SEND, 2500)
            if answer == "send":
                # Once started it must be recorded, even if the user silences Kore now.
                await self._say(await asyncio.shield(self.bridge.scheduler.spawn(self._send(message))))
                return
            if answer != "repeat":
                break
        await self._say("No envié nada.")

    async def _send(self, message: SendMessage) -> str:
        try:
            reply = await self.bridge.send(message)
        except ProviderError as exc:
            return exc.message
        return "Enviado." if reply.startswith("Enviado") else reply
