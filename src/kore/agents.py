"""Run one Claude Code task at a time, in its own folder and without tools that execute commands."""
import asyncio
import json
import os
import signal
import sys
from contextlib import suppress
from pathlib import Path

from . import delegate, trials
from .catalog import AppError

TIME_LIMIT = 30 * 60
MAX_REPORT = 4000
_TOOLS = "Read,Glob,Grep,Edit,Write"
# Neither Kore's own keys nor the graphical session.
_ENVIRONMENT = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
                "XDG_STATE_HOME", "CLAUDE_CONFIG_DIR", "HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy")


def command(task: delegate.AgentTask, skills: Path | None) -> list[str]:
    """The restricted mode confines the files to these folders and ignores the hooks and settings of the project."""
    readable = ([] if task.base else [task.path]) + ([skills] if skills else [])
    settings = {"permissions": {"deny": [f"Edit(/{path}/**)" for path in readable]}}
    return [delegate.executable(), "-p", "--restricted", "--strict-mcp-config", "--no-session-persistence",
            "--permission-mode", "acceptEdits", "--permission-prompts", "none", "--output-format", "json",
            "--tools", _TOOLS, "--allowedTools", _TOOLS, "--settings", json.dumps(settings),
            *(["--add-dir", *map(str, readable)] if readable else [])]


def instructions(task: delegate.AgentTask, folder: Path, skills: Path | None) -> str:
    parts = [f"Objetivo:\n{task.goal}"]
    if task.limits:
        parts.append(f"Límites:\n{task.limits}")
    parts.append(f"Criterios para aceptarla:\n{task.criteria}")
    if task.base:
        parts.append(f"Trabaja en {folder}, una copia del proyecto {task.path.name}.")
    else:
        parts.append(f"Lee el proyecto en {task.path}, que es de solo lectura, y escribe los archivos nuevos en {folder}.")
    if skills:
        parts.append("El usuario nombra estas skills. Lee su SKILL.md y síguelo en lo que puedas: "
                     + ", ".join(str(skills / name / "SKILL.md") for name in task.skills()) + ".")
    parts.append("No puedes ejecutar comandos ni pruebas: di qué falta ejecutar o comprobar, sin darlo por hecho. El usuario no "
                 "puede contestar durante la tarea. Al terminar resume en español, en pocas líneas, qué hiciste y qué queda pendiente.")
    return "\n\n".join(parts)


def _outcome(code: int, output: bytes, errors: bytes) -> tuple[str, str]:
    try:
        data = json.loads(output)
        text = str(data.get("result") or "").strip()
        if code == 0 and not data.get("is_error"):
            return "done", text[:MAX_REPORT] or "Claude Code no dejó un resumen."
    except (ValueError, AttributeError):
        text = ""
    text = text or errors.decode("utf-8", "replace").strip()[-500:] or f"código {code}"
    return "failed", f"Claude Code terminó con un error: {text[:MAX_REPORT]}"


class Runner:
    def __init__(self, announce):
        self.announce = announce
        self.tests = trials.Tester(announce)
        self.number = 0  # The task in progress.
        self.work: asyncio.Task | None = None

    async def run(self) -> None:
        """Live with the service: a task never outlives it."""
        try:
            await asyncio.to_thread(delegate.interrupt)
        except AppError as exc:
            print(f"kore: tareas: {exc}", file=sys.stderr, flush=True)
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.gather(self._end("interrupted"), self.tests.end(), return_exceptions=True)

    async def approve(self, action) -> str:
        if isinstance(action, (delegate.RemoveTask, delegate.AcceptTask)):
            return await asyncio.to_thread(action.apply)
        if isinstance(action, delegate.TestTask):
            return await self.tests.start(action.number, action.command)
        if isinstance(action, delegate.StartTask):
            number, task = action.number, action.task
            if self.number:
                raise AppError(f"La tarea {self.number} sigue en marcha. Espera a que termine o detenla.")
        else:
            task = action
            number = await asyncio.to_thread(task.save)
            if self.number:
                return (f"Guardé la tarea {number}, pero la {self.number} sigue en marcha. Cuando termine di "
                        f"«empieza la tarea {number} de Claude».")
        self.number = number  # Before any wait, so that two approvals cannot start together.
        try:
            folder = await asyncio.to_thread(delegate.begin, number, task)
        except BaseException:
            self.number = 0
            raise
        self.work = asyncio.create_task(self._work(number, task, folder))
        return (f"Claude Code empezó la tarea {number} en {task.path.name}. Te aviso cuando termine. Puedes decir "
                f"«muestra la tarea {number} de Claude» o «detén la tarea {number} de Claude».")

    async def stop(self, number: int) -> str:
        if number != self.number:
            return f"La tarea {number} de Claude Code no está en marcha. Para quitarla di «borra la tarea {number} de Claude»."
        if not self.work:
            raise AppError(f"La tarea {number} está arrancando. Espera un momento y detenla.")
        await self._end("cancelled")
        return f"Detuve la tarea {number}. Lo que Claude Code ya escribió sigue en su copia."

    async def _end(self, state: str) -> None:
        number, work = self.number, self.work
        if not number or not work:
            return
        if work.cancel():
            await asyncio.gather(work, return_exceptions=True)
            if work.cancelled():
                self.number, self.work = 0, None  # It may not have reached its own cleanup.
                delegate.finish(number, state, "")

    async def _work(self, number: int, task: delegate.AgentTask, folder: Path) -> None:
        try:
            try:
                state, report = await self._claude(task, folder)
            except TimeoutError:
                state, report = "failed", f"Pasaron {TIME_LIMIT // 60} minutos y la detuve."
            except (OSError, AppError) as exc:
                state, report = "failed", f"No pude iniciar Claude Code: {exc}"
            try:
                delegate.finish(number, state, report)
            except AppError as exc:
                print(f"kore: tareas: {exc}", file=sys.stderr, flush=True)
        finally:
            self.number, self.work = 0, None
        title = f"Claude Code terminó la tarea {number}" if state == "done" else f"La tarea {number} de Claude Code falló"
        await self.announce(title, f"{task.path.name}: revísala en + → Ver tareas de Claude.")

    @staticmethod
    async def _claude(task, folder) -> tuple[str, str]:
        skills = delegate.skills_folder() if task.skills() else None
        environment = {key: os.environ[key] for key in _ENVIRONMENT if key in os.environ}
        process = await asyncio.create_subprocess_exec(
            *command(task, skills), cwd=folder, env=environment | {"PATH": "/usr/local/bin:/usr/bin:/bin"},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True)
        try:
            async with asyncio.timeout(TIME_LIMIT):
                output, errors = await process.communicate(instructions(task, folder, skills).encode())
            return _outcome(process.returncode, output, errors)
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)  # Its own session: only Claude Code and its children.
                await process.wait()
