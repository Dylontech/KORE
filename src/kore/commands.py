"""Run one proposed shell command as the user. Only an approved sudo command can elevate."""
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .catalog import AppError
from .desktop import launch_environment

COMMAND_WAIT = 45  # Leaves room for the planner inside the bridge's chat deadline.
MAX_OUTPUT = 4000
_ELEVATED = re.compile(r"(?<![\w-])(?:sudo|doas|pkexec|run0)(?![\w-])|(?:^|[;&|(\n])\s*su(?=\s|$)")
# There is no terminal for a password. pkexec asks in the desktop's own dialog.
_SUDO = re.compile(r"(^|[;&|(\n]\s*)sudo +(?![A-Za-z_]\w*=)(?=[\w./~\"'$])")
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|[^\S\n\t ]|[\x00-\x08\x0e-\x1f\x7f]")


class CommandAction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    command: str = Field(min_length=1, max_length=4000)
    purpose: str = Field("", max_length=300)

    @field_validator("command")
    @classmethod
    def printable(cls, value: str) -> str:
        # The reviewed text must be exactly the text that runs.
        if not value.strip() or not all(c.isprintable() or c in "\n\t" for c in value):
            raise ValueError("Comando no válido")
        return value.strip()

    @property
    def elevated(self) -> bool:
        return bool(_ELEVATED.search(self.command))

    def describe(self) -> tuple[str, str]:
        reason = ("¿Autorizas ejecutar este comando con permisos de administrador (sudo)?"
                  if self.elevated else "¿Autorizas ejecutar este comando?")
        scope = self.command + (f"\n\n{self.purpose}" if self.purpose else "")
        if self.elevated:
            scope += "\n\nEl sistema pedirá tu contraseña en su propio diálogo. Kore no la recibe."
        return reason, scope

    def _argv(self) -> list[str]:
        # A scope lets long tasks outlive a kored restart. systemd must not expand ${...} itself.
        argv = ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect",
                "--expand-environment=no", "--"]
        if self.elevated:
            return [*argv, "/usr/bin/bash", "-c", _SUDO.sub(r"\1pkexec --keep-cwd ", self.command)]
        # The kernel, not the pattern above, stops an undetected sudo from elevating.
        return [*argv, "/usr/bin/setpriv", "--no-new-privs", "/usr/bin/bash", "-c", self.command]

    def apply(self, *, session_environment: dict[str, str] | None = None) -> str:
        env = launch_environment(session_environment)
        keep = False
        try:
            # A file, not a pipe: a background child must not block the reply.
            with NamedTemporaryFile("w+b", prefix="kore-", suffix=".log", delete=False) as log:
                try:
                    process = subprocess.Popen(
                        self._argv(), env=env, cwd=Path.home(), stdin=subprocess.DEVNULL,
                        stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                    )
                    try:
                        code = process.wait(timeout=COMMAND_WAIT)
                    except subprocess.TimeoutExpired:
                        code, keep = None, True  # Killing an update halfway is worse.
                    size = log.seek(0, os.SEEK_END)
                    log.seek(max(0, size - MAX_OUTPUT * 4))
                    output = log.read().decode("utf-8", "replace")
                finally:
                    if not keep:
                        Path(log.name).unlink(missing_ok=True)
        except OSError as exc:
            raise AppError("No pude iniciar el comando. Revisa la sesión de systemd.") from exc
        output = _ANSI.sub("", output).replace("```", "'''").strip()
        if len(output) > MAX_OUTPUT:
            output = "[…]\n" + output[-MAX_OUTPUT:]
        if code is None:
            status = ("El comando sigue en ejecución o espera tu contraseña. No lo repitas. "
                      f"Su salida se guarda en {log.name}.")
        elif code:
            status = f"El comando terminó con error (código {code})."
        else:
            status = "Comando ejecutado."
        reply = f"{status}\n\n```bash\n{self.command.replace('```', chr(39) * 3)}\n```"
        return reply + (f"\n\nSalida:\n\n```text\n{output}\n```" if output else "")


def parse_command(reply: str) -> CommandAction | None:
    """Accept only a whole JSON reply whose action is run; anything else is not a command."""
    text = reply.strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    try:
        plan = json.loads(text)
    except ValueError:
        return None
    if not isinstance(plan, dict) or plan.pop("action", None) != "run":
        return None
    try:
        return CommandAction.model_validate(plan)
    except ValidationError as exc:
        raise AppError("La API no propuso un comando válido. No ejecuté nada.") from exc
