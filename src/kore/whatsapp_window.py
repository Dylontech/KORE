"""Chats shown in the panel, beside Kore. A token fixes the chat: the panel never chooses who gets a message."""
import asyncio
import os
import secrets
import shutil
import struct
import tempfile
import time
from base64 import b64decode, b64encode
from dataclasses import dataclass, field
from pathlib import Path

from . import activity, whatsapp
from .notify import run_helper
from .whatsapp import Chat, SendMessage, WhatsAppError

SHOWN = 30
IN_VIEW = 7  # The window asks every two seconds.
EXPIRES = 3600
DOWNLOADS = 2
MAX_PIXELS = 25_000_000
MAX_STICKER = 1024
SUFFIX = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "audio": ".ogg", "video": ".mp4"}


def media_folder() -> Path:
    return Path(os.getenv("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "kore/media"


def remove_leftovers() -> None:
    """At start: a crash may have left decrypted files."""
    if not media_folder().is_symlink():
        shutil.rmtree(media_folder(), ignore_errors=True)


def _jpeg_size(data: bytes) -> tuple[int, int]:
    at = 2
    while at + 9 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
        elif 0xC0 <= marker <= 0xCF and marker not in {0xC4, 0xC8, 0xCC}:
            height, width = struct.unpack(">HH", data[at + 5:at + 9])
            return width, height
        else:
            at += 2 + int.from_bytes(data[at + 2:at + 4], "big")
    return 0, 0


def picture(data: bytes) -> tuple[str, int, int, bool]:
    """Type, size and whether it moves, from the file itself and not from what the sender says."""
    kind, width, height, moves = "", 0, 0, False
    if data[:3] == b"\xff\xd8\xff":
        kind, (width, height) = "image/jpeg", _jpeg_size(data)
    elif data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        kind, (width, height) = "image/png", struct.unpack(">II", data[16:24])
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        kind = "image/webp"
        if data[12:16] == b"VP8X":
            moves = bool(data[20] & 2)
            width, height = (int.from_bytes(data[at:at + 3], "little") + 1 for at in (24, 27))
        elif data[12:16] == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            width, height = (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        elif data[12:16] == b"VP8 ":
            width, height = (value & 0x3FFF for value in struct.unpack("<HH", data[26:30]))
    # A tiny file can describe an enormous picture.
    if not width or not height or width * height > MAX_PIXELS or (moves and max(width, height) > MAX_STICKER):
        raise WhatsAppError("No puedo mostrar esa imagen. Mírala en tu teléfono.")
    return kind, width, height, moves


def _thumbnail(encoded: str) -> str:
    try:
        data = b64decode(encoded)
        kind, *_ = picture(data)
    except (ValueError, struct.error, WhatsAppError):
        return ""
    return f"data:{kind};base64,{b64encode(data).decode()}"


@dataclass
class Window:
    chat: Chat
    used: float
    folder: Path
    files: dict[str, dict] = field(default_factory=dict)


async def _show(token: str) -> str:
    # The panel may be registered under another display than the one the service sees.
    session = await asyncio.to_thread(activity.session)
    return await run_helper(session, "/usr/bin/qs", "ipc", "--any-display", "--config", "kore", "call", "kore", "reply", token, limit=5)


class Windows:
    def __init__(self, bridge, show=_show):
        self.bridge = bridge
        self.show = show
        self.open: dict[str, Window] = {}
        self.slots = asyncio.Semaphore(DOWNLOADS)

    async def start(self, chat: str, name: str) -> None:
        self._expire()
        token = secrets.token_hex(24)  # Never starts with "-", which qs would take for an option.
        self.open[token] = Window(Chat(chat, name), time.monotonic(), media_folder() / secrets.token_hex(8))
        if await self.show(token) != "ok":
            self.close(token)
            await self.bridge.scheduler.announce("No pude abrir el chat", "Abre el panel de Kore e inténtalo de nuevo.")
            raise WhatsAppError("El panel de Kore no está abierto.")

    def watching(self, chat: str) -> bool:
        now = time.monotonic()
        return any(window.chat.jid == chat and now - window.used < IN_VIEW for window in self.open.values())

    def close(self, token: str) -> None:
        if window := self.open.pop(token, None):
            shutil.rmtree(window.folder, ignore_errors=True)

    def clear(self) -> None:
        for token in list(self.open):
            self.close(token)

    def _expire(self) -> None:
        now = time.monotonic()
        for token in [token for token, window in self.open.items() if now - window.used > EXPIRES]:
            self.close(token)

    def _window(self, token: str) -> Window:
        self._expire()
        if not (window := self.open.get(token)):
            raise WhatsAppError("Este chat ya no está disponible. Ábrelo de nuevo.")
        window.used = time.monotonic()
        return window

    async def view(self, token: str) -> dict:
        window = self._window(token)
        window.chat, found = await asyncio.to_thread(whatsapp.conversation, window.chat, SHOWN)
        messages = []
        for item in found:
            media = item.pop("media")
            if media:
                item |= {"kind": media.get("kind", "audio"), "seconds": int(media.get("seconds") or 0),
                         "thumb": _thumbnail(media["thumb"]) if media.get("thumb") else ""}
            messages.append(item)
        return {"name": window.chat.name, "detail": window.chat.detail, "online": self.bridge.state == "open",
                "messages": messages}

    async def send(self, token: str, text: str) -> tuple[bool, str]:
        """Whether it was sent, and otherwise why. Writing it in this chat is the permission."""
        if not text.strip():
            raise WhatsAppError("Escribe un mensaje.")
        reply = await self.bridge.send(SendMessage(self._window(token).chat, text.strip()))
        return (True, "") if reply.startswith("Enviado") else (False, reply)

    async def media(self, token: str, number: str) -> dict:
        window = self._window(token)
        if number in window.files:
            return window.files[number]
        found = await asyncio.to_thread(whatsapp.stored, window.chat.jid, [number])
        if not found or not found[0]["media"]:
            raise WhatsAppError("Ese archivo ya no está disponible. Míralo en tu teléfono.")
        media = found[0]["media"]
        async with self.slots:
            data = await self.bridge.media(media)
        if self.open.get(token) is not window:
            raise WhatsAppError("Este chat ya se cerró.")
        kind = media.get("kind", "audio")
        result = {"kind": kind, "width": 0, "height": 0, "moves": False}
        if kind in {"image", "sticker"}:
            try:
                mime, result["width"], result["height"], result["moves"] = picture(data)
            except struct.error as exc:
                raise WhatsAppError("No puedo mostrar esa imagen. Mírala en tu teléfono.") from exc
        elif kind == "video" and data[4:8] != b"ftyp":
            raise WhatsAppError("No reconozco ese video. Míralo en tu teléfono.")
        else:
            mime = kind
        path = window.folder / (secrets.token_hex(8) + SUFFIX[mime])
        await asyncio.to_thread(self._save, path, data)
        window.files[number] = result | {"path": str(path)}
        return window.files[number]

    @staticmethod
    def _save(path: Path, data: bytes) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as file:
            file.write(data)
