"""Desktop notices through notify-send and PipeWire. Never a shell, never fatal."""
import asyncio
import html
import os
import sys
from contextlib import suppress

SOUNDS = "/usr/share/sounds/freedesktop/stereo/"
ALARM = SOUNDS + "alarm-clock-elapsed.oga"
MESSAGE = SOUNDS + "message-new-instant.oga"


async def _spawn(*argv, **kwargs):
    try:
        return await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, **kwargs,
        )
    except OSError as exc:
        print(f"kore: no se pudo iniciar {argv[0]}: {exc.strerror}", file=sys.stderr, flush=True)
        return None


async def _finish(process) -> None:
    if process and process.returncode is None:
        with suppress(ProcessLookupError):
            process.terminate()
        await process.wait()


class Notice:
    """One visible notification, waiting for a button or its dismissal."""
    def __init__(self, process, number: str):
        self.process = process
        self.number = number

    async def answer(self) -> str:
        """The chosen action, or an empty string if it was closed."""
        line = await self.process.stdout.readline()
        await self.process.wait()
        return line.decode("utf-8", "replace").strip()

    async def release(self) -> None:
        """Stop waiting without removing the notice from the desktop."""
        await _finish(self.process)

    async def close(self) -> None:
        if self.process.returncode is None:
            closing = await _spawn(
                "busctl", "--user", "call", "org.freedesktop.Notifications",
                "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
                "CloseNotification", "u", self.number, stdout=asyncio.subprocess.DEVNULL,
            )
            if closing:
                with suppress(TimeoutError):
                    await asyncio.wait_for(closing.wait(), 3)
                await _finish(closing)
        await _finish(self.process)


class Desktop:
    async def show(self, title: str, body: str, *, critical: bool = False,
                   actions: dict[str, str] | None = None) -> Notice | None:
        """None when the desktop did not accept it, so the caller can retry."""
        if not os.getenv("DBUS_SESSION_BUS_ADDRESS") and not os.getenv("XDG_RUNTIME_DIR"):
            return None
        buttons = [f"--action={key}={label}" for key, label in (actions or {}).items()]
        process = await _spawn(
            "notify-send", "--app-name=Kore", "--print-id", "--wait",
            "--urgency=" + ("critical" if critical else "normal"),
            *(["--expire-time=0"] if critical else []), *buttons, "--",
            title.replace("\0", ""), html.escape(body.replace("\0", ""), quote=False),
            stdout=asyncio.subprocess.PIPE,
        )
        if process is None:
            return None
        try:
            number = (await asyncio.wait_for(process.stdout.readline(), 5)).decode().strip()
        except TimeoutError:
            number = ""
        except asyncio.CancelledError:
            await _finish(process)
            raise
        if not number.isdigit():
            await _finish(process)
            return None
        return Notice(process, number)

    async def play(self, sound: str) -> None:
        player = await _spawn("pw-play", sound, stdout=asyncio.subprocess.DEVNULL)
        if player:
            try:
                await asyncio.wait_for(player.wait(), 30)
            except TimeoutError:
                pass
            finally:
                await _finish(player)


async def run_helper(session: dict[str, str], *command: str, limit: float, line: str = "") -> str:
    """The output of a helper, or an empty string if it failed."""
    try:
        process = await asyncio.create_subprocess_exec(
            *command, env=os.environ | session, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        return ""
    try:
        out, _ = await asyncio.wait_for(process.communicate(line.encode()), limit)
        return out.decode("utf-8", "replace").strip() if process.returncode == 0 else ""
    except TimeoutError:
        return ""
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            await process.wait()
