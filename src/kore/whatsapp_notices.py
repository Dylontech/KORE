"""When to tell the user about WhatsApp messages: once at the start and once when the person is done writing."""
import asyncio
import sys
import time
from contextlib import suppress
from dataclasses import dataclass, field

from . import whatsapp
from .mail import clean
from .notify import MESSAGE
from .providers import ProviderError

READ_WAIT = 5  # The phone may be showing the chat already: its read receipt needs a moment.
ACTIVE = 120  # After reading or answering on another device, the user is probably still there.
SETTLE = 40  # Silence that means the person is done.
LONGEST = 180  # Someone who never stops must not delay it for ever.
OFFER = 600  # How long the buttons of a notice work.


@dataclass(eq=False)
class Group:
    chat: str
    items: list[dict]
    first: float
    last: float
    more: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None


class Notices:
    def __init__(self, scheduler, open_chat, watching):
        self.scheduler = scheduler
        self.open_chat = open_chat  # Shows the chat in a window of Kore.
        self.watching = watching  # Whether that window is already in view.
        self.tell = lambda items: None  # Says them aloud.
        self.hush = lambda chat, unasked: None  # Stops talking about a chat.
        self.groups: dict[str, Group] = {}
        self.shown: dict[str, asyncio.Task] = {}
        self.seen: dict[str, float] = {}

    def add(self, items: list[dict]) -> None:
        now = time.monotonic()
        for item in items:
            chat = item["chat"]
            if self.watching(chat):
                continue
            if group := self.groups.get(chat):
                group.items.append(item)
                group.last = now
                group.more.set()
                continue
            group = self.groups[chat] = Group(chat, [item], now, now)
            group.task = self.scheduler.spawn(self._follow(group))

    async def elsewhere(self, chat: str) -> None:
        """Read or answered on another device."""
        now = time.monotonic()
        self.seen[chat] = now
        if group := self.groups.get(chat):
            # Only the delay: it tells whether READ_WAIT is long enough.
            print(f"kore: whatsapp: leído en otro dispositivo a los {now - group.first:.1f} s", file=sys.stderr, flush=True)
        if not await asyncio.to_thread(whatsapp.unread, chat):
            self.drop(chat)
            self.hush(chat, True)

    def drop(self, chat: str) -> None:
        """Forget a chat that needs no more attention, and take its notice away."""
        if group := self.groups.pop(chat, None):
            group.task.cancel()
        if task := self.shown.pop(chat, None):
            task.cancel()

    def clear(self) -> None:
        for chat in {*self.groups, *self.shown}:
            self.drop(chat)
        self.seen.clear()

    async def _follow(self, group: Group) -> None:
        try:
            shown = False
            if time.monotonic() - self.seen.get(group.chat, -ACTIVE) >= ACTIVE:
                await asyncio.sleep(READ_WAIT)
                shown = await self._show(group)
            while (left := min(group.last + SETTLE, group.first + LONGEST) - time.monotonic()) > 0:
                group.more.clear()
                with suppress(TimeoutError):
                    await asyncio.wait_for(group.more.wait(), left)
        finally:
            # What arrives from now on is another group.
            if self.groups.get(group.chat) is group:
                del self.groups[group.chat]
        if self.watching(group.chat) or not await asyncio.to_thread(whatsapp.unread, group.chat):
            return
        saved = await asyncio.to_thread(whatsapp.account)
        if not saved or not saved["notify"]:
            return
        if len(group.items) > 1 or not shown:
            await self._show(group, sound=not saved["voice"])
        if saved["voice"]:
            self.tell(group.items)

    async def _show(self, group: Group, *, sound: bool = True) -> bool:
        if self.watching(group.chat):
            return False
        items = list(group.items)
        found = await asyncio.to_thread(whatsapp.stored, group.chat, [item["id"] for item in items])
        if not found:
            return False  # Deleted meanwhile.
        name, count = clean(items[0]["name"], 80), len(found)
        title = f"{name} te mandó " + ("un mensaje" if count == 1 else f"{count} mensajes")
        body = "\n".join(clean(item["text"], 200) for item in found[-3:])
        if old := self.shown.pop(group.chat, None):
            old.cancel()
        notice = await self.scheduler.desktop.show(title, body, actions={"open": "Abrir", "later": "Ahora no"})
        if notice is None:
            return False
        self.shown[group.chat] = self.scheduler.spawn(self._attend(group.chat, name, notice, sound))
        return True

    async def _attend(self, chat: str, name: str, notice, sound: bool) -> None:
        playing = asyncio.create_task(self.scheduler.desktop.play(MESSAGE)) if sound else None
        answer = ""
        try:
            async with asyncio.timeout(OFFER):
                answer = await notice.answer()
        except TimeoutError:
            await notice.release()
        except asyncio.CancelledError:
            await notice.close()
            raise
        finally:
            if playing:
                playing.cancel()
                await asyncio.gather(playing, return_exceptions=True)
            if self.shown.get(chat) is asyncio.current_task():
                del self.shown[chat]
        if answer in {"open", "later"}:
            self.drop(chat)
            self.hush(chat, False)
        if answer == "open":
            with suppress(ProviderError):
                await self.open_chat(chat, name)
