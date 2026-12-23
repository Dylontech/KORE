import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
import errno
import secrets
import time
from typing import Any

from .config import API_TIMEOUT, OLLAMA_TIMEOUT
from .files import FileError, Proposal, parse_action
from .providers import ADVANCED_PROMPT, ExternalProvider, ProviderError, RoutedProvider


@dataclass(frozen=True)
class Approval:
    request_id: str
    message: str
    planner: ExternalProvider
    proposal: Proposal | None = None
    local_timeout: bool = False
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    expires: float = field(default_factory=lambda: time.monotonic() + 300)

    @property
    def kind(self):
        return "apply" if self.proposal else "send"

    def matches(self, request_id, message, decision, token, external_approved):
        if message != self.message:
            return False
        if external_approved:
            # Older panels confirm only the outbound message, under a new turn ID.
            return self.kind == "send" and not decision and not token
        return (
            self.request_id == request_id and token == self.token
            and decision in {self.kind, "cancel"}
        )

    def describe(self, provider) -> tuple[str, str]:
        model = f"{self.planner.name} · {self.planner.model}"
        if self.proposal:
            return (
                f"Propuesta de {model}. ¿Autorizas este cambio local?",
                self.proposal.preview(),
            )
        local = provider.local
        if (local.name == self.planner.name and local.model == self.planner.model
                and local.url == self.planner.url):
            notice = f"Ya usas {model}. Usaré esa misma API para esta tarea."
        else:
            current = getattr(local, "model", None) or local.name
            prefix = "Ollama agotó el tiempo de espera. Si aceptas, cambiaré" if self.local_timeout else "Cambiaré"
            notice = f"{prefix} temporalmente de {current} a {model}."
        return (
            notice,
            f"Esta tarea puede implicar cambios en el sistema. Enviaré solo este mensaje "
            f"a la API externa ({self.planner.url}), sin historial ni archivos. "
            "Cualquier cambio requerirá otra autorización.\n\n" + self.message,
        )


@dataclass(frozen=True)
class Turn:
    message: str
    result: tuple[str, str, str]
    conversational: bool


@dataclass
class Session:
    results: OrderedDict[str, Turn] = field(default_factory=OrderedDict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: Approval | None = None


class ConversationStore:
    def __init__(self, provider: Any):
        self.provider = provider
        self.sessions: OrderedDict[str, Session] = OrderedDict()

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            if len(self.sessions) >= 32:
                oldest = next((key for key, s in self.sessions.items() if not s.lock.locked()), None)
                if oldest is None:
                    raise ProviderError("busy", "Todas las sesiones están ocupadas.")
                del self.sessions[oldest]
            self.sessions[session_id] = Session()
        self.sessions.move_to_end(session_id)
        return self.sessions[session_id]

    async def chat(
        self, session_id: str, request_id: str, message: str, external_approved: bool = False,
        approval_id: str | None = None, decision: str | None = None,
        *, resume_after: str | None = None,
    ) -> tuple[str, str, str] | Approval:
        if resume_after is not None and (decision or approval_id or external_approved):
            raise ProviderError("request_conflict", "Una edición requiere una solicitud nueva.")
        session = self._session(session_id)
        if request_id in session.results:
            turn = session.results[request_id]
            if turn.message != message:
                raise ProviderError("request_conflict", "El request_id ya se usó con otro mensaje.")
            return turn.result
        if session.lock.locked():
            raise ProviderError("busy", "La sesión ya está procesando una solicitud.")
        async with session.lock:
            pending = session.pending
            if pending and pending.expires <= time.monotonic():
                session.pending = pending = None
            if pending and pending.request_id == request_id and pending.message != message:
                raise ProviderError("request_conflict", "El mensaje de la solicitud cambió.")

            conversational = not (decision or approval_id or external_approved)
            if not conversational:
                if (not pending or pending.planner is not self.provider.external
                        or not pending.matches(request_id, message, decision, approval_id, external_approved)):
                    raise ProviderError("approval_invalid", "Autorización inválida o vencida. Vuelve a solicitarla.")
                session.pending = None
                if decision == "cancel":
                    result = ("Solicitud cancelada. No hice cambios.", "neutral", self.provider.name)
                else:
                    result = await self._approved(pending, request_id)
                    if self.sessions.get(session_id) is not session:
                        raise ProviderError("approval_invalid", "La sesión cambió.")
                    if isinstance(result, Approval):
                        session.pending = result
                        return result
            else:
                if pending and pending.request_id == request_id:
                    return pending
                session.pending = None
                if resume_after is not None:
                    # Do not replay or resend text from the panel. If the preceding turn
                    # expired or the provider changed, there is no earlier context to keep.
                    while session.results and next(reversed(session.results)) != resume_after:
                        session.results.popitem()
                if isinstance(self.provider, RoutedProvider):
                    planner = self.provider.planner(message)
                    if planner:
                        session.pending = Approval(request_id, message, planner)
                        return session.pending
                turns = []
                for turn in session.results.values():
                    # Never leak rejected messages or local file paths to a later chat API.
                    if turn.conversational:
                        turns.append({"role": "user", "content": turn.message})
                        turns.append({"role": "assistant", "content": turn.result[0]})
                turns.append({"role": "user", "content": message})
                source = self.provider.name
                try:
                    reply, emotion = await self._complete(self.provider, turns)
                except ProviderError as exc:
                    if (exc.code != "timeout" or source != "ollama"
                            or not isinstance(self.provider, RoutedProvider)
                            or self.sessions.get(session_id) is not session):
                        raise
                    planner = self.provider.external
                    if not planner or not planner.url or not planner.model:
                        raise
                    session.pending = Approval(request_id, message, planner, local_timeout=True)
                    return session.pending
                result = reply, emotion, source

            session.results[request_id] = Turn(message, result, conversational)
            if len(session.results) > 10:
                session.results.popitem(last=False)
            return result

    async def _complete(self, provider, turns, **kwargs):
        try:
            async with asyncio.timeout(OLLAMA_TIMEOUT if provider.name == "ollama" else API_TIMEOUT):
                return await provider.complete(turns, **kwargs)
        except TimeoutError as exc:
            raise ProviderError("timeout", "Se agotó el tiempo de respuesta. Vuelve a intentarlo.") from exc

    async def _approved(self, pending: Approval, request_id: str):
        try:
            if pending.proposal:
                reply = await asyncio.to_thread(pending.proposal.apply)
                return reply, "neutral", self.provider.name
            reply, emotion = await self._complete(
                pending.planner, [{"role": "user", "content": pending.message}],
                prompt=ADVANCED_PROMPT,
            )
            action = parse_action(reply)
            if not action:
                return reply, emotion, pending.planner.name
            proposal = await asyncio.to_thread(Proposal.prepare, action)
            return Approval(request_id, pending.message, pending.planner, proposal)
        except FileError as exc:
            raise ProviderError("file_error", str(exc)) from exc
        except UnicodeError as exc:
            raise ProviderError("file_error", "El texto no tiene una codificación UTF-8 válida.") from exc
        except OSError as exc:
            message = {
                errno.ENOENT: "No se encontró la carpeta de trabajo o la ruta cambió.",
                errno.EACCES: "No tengo permisos de acceso en esa ubicación.",
                errno.EPERM: "El sistema no permite esta operación.",
                errno.EROFS: "La ubicación es de solo lectura.",
                errno.ENOSPC: "No hay suficiente espacio disponible.",
                errno.ENAMETOOLONG: "El nombre o la ruta son demasiado largos.",
                errno.EXDEV: "No se puede mover entre sistemas de archivos distintos.",
                errno.EEXIST: "El destino ya existe. Elige otro nombre.",
            }.get(exc.errno, f"No se pudo completar la operación (error del sistema: {exc.errno}).")
            raise ProviderError("file_error", message) from exc

    def clear(self, session_id: str) -> None:
        self.sessions.pop(session_id, None)
