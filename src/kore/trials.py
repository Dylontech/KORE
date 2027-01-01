"""Run the tests of a project on what a task wrote: isolated, without network, and discarding whatever they write."""
import asyncio
import os
import shutil
import signal
import sys
from contextlib import suppress
from pathlib import Path

from . import delegate
from .catalog import AppError
from .commands import _ANSI
from .review import visible

TIME_LIMIT = 10 * 60
MAX_OUTPUT = 6000
_ENVIRONMENT = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "XDG_CONFIG_HOME", "XDG_DATA_HOME")


def isolated(command: str, folder: Path) -> list[str]:
    """Everything is read-only except throwaway layers. /run is hidden: its sockets would reach the session."""
    bwrap = shutil.which("bwrap", path="/usr/local/bin:/usr/bin")
    if not bwrap:
        raise AppError("Para ejecutar pruebas aisladas instala bubblewrap (bwrap).")
    return [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--ro-bind", "/", "/",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run", "--tmpfs", "/tmp", "--dir", "/tmp/cache",
            "--perms", "0700", "--dir", "/tmp/run", "--overlay-src", str(folder), "--tmp-overlay", str(folder),
            "--chdir", str(folder), "--", "/usr/bin/bash", "-c", command]


class Tester:
    """One run at a time. It never outlives the service."""
    def __init__(self, announce):
        self.announce = announce
        self.number = 0
        self.work: asyncio.Task | None = None

    async def start(self, number: int, command: str) -> str:
        if self.number:
            raise AppError(f"Las pruebas de la tarea {self.number} siguen en marcha. Espera o detenlas.")
        self.number = number  # Before any wait, so that two runs cannot start together.
        try:
            arguments = isolated(command, delegate.workspace(number))  # Before it is marked as running.
            project = await asyncio.to_thread(delegate.begin_trial, number, command)
        except BaseException:
            self.number = 0
            raise
        self.work = asyncio.create_task(self._work(number, arguments, project))
        return f"Empecé las pruebas de la tarea {number}. Te aviso cuando terminen."

    async def stop(self, number: int) -> str:
        if number != self.number:
            return f"No hay pruebas en marcha de la tarea {number}."
        if not self.work:
            raise AppError("Las pruebas están arrancando. Espera un momento y detenlas.")
        await self.end()
        return f"Detuve las pruebas de la tarea {number}."

    async def end(self) -> None:
        number, work = self.number, self.work
        if number and work and work.cancel():
            await asyncio.gather(work, return_exceptions=True)
            if work.cancelled():
                self.number, self.work = 0, None  # It may not have reached its own cleanup.
                delegate.finish_trial(number, "stopped", "Se detuvieron antes de terminar.", "")

    async def _work(self, number: int, arguments: list[str], project: Path) -> None:
        output = bytearray()
        try:
            try:
                code = await self._run(arguments, project, output)
                state = "failed" if code else "passed"
                summary = f"Fallaron, con código {code}." if code else "Pasaron."
            except TimeoutError:
                state, summary = "failed", f"Las detuve a los {TIME_LIMIT // 60} minutos."
            except OSError as exc:
                state, summary = "failed", f"No pude iniciarlas: {exc.strerror}."
            text = visible(_ANSI.sub("", output.decode("utf-8", "replace"))).strip()
            if len(text) > MAX_OUTPUT:
                text = "[…]\n" + text[-MAX_OUTPUT:]
            try:
                delegate.finish_trial(number, state, summary, text)
            except AppError as exc:
                print(f"kore: pruebas: {exc}", file=sys.stderr, flush=True)
        finally:
            self.number, self.work = 0, None
        await self.announce(f"Pruebas de la tarea {number}: {'pasaron' if state == 'passed' else 'fallaron'}",
                            "Revísalas en + → Ver tareas de Claude.")

    @staticmethod
    async def _run(arguments: list[str], project: Path, output: bytearray) -> int:
        environment = {key: os.environ[key] for key in _ENVIRONMENT if key in os.environ} | {
            "PATH": f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin:/bin", "PROYECTO": str(project),
            "TMPDIR": "/tmp", "XDG_CACHE_HOME": "/tmp/cache", "XDG_RUNTIME_DIR": "/tmp/run"}
        process = await asyncio.create_subprocess_exec(
            *arguments, env=environment, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        try:
            async with asyncio.timeout(TIME_LIMIT):
                while piece := await process.stdout.read(65536):
                    output += piece
                    del output[:-4 * MAX_OUTPUT]  # Only the end is shown.
                return await process.wait()
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)  # Its own session: bwrap takes its children with it.
                await process.wait()
