import asyncio
import errno
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from . import history
from .apps import (
    AppError,
    Launch,
    LaunchGroup,
    UnknownAppError,
    learn_alias,
    parse_launch,
    resolve_app_answer,
    system_catalog,
)
from .catalog import normalize
from .config import API_TIMEOUT, OLLAMA_TIMEOUT
from .contracts import ChatsRequest
from .files import FileError, Proposal, parse_action
from .hyprland import DesktopStep, parse_desktop
from .observability import execution_event
from .policy import Capability
from .providers import ADVANCED_PROMPT, ExternalProvider, ProviderError, RoutedProvider
from .web import search_query, web_search
from .workflows import RoutineChange, Workflow, parse_workflow


@dataclass(frozen=True)
class Approval:
    request_id: str
    message: str
    planner: ExternalProvider | None = None
    proposal: Proposal | None = None
    local_action: Launch | LaunchGroup | DesktopStep | RoutineChange | Workflow | None = None
    local_timeout: bool = False
    web_query: str | None = None
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    expires: float = field(default_factory=lambda: time.monotonic() + 300)
    desktop_session: dict[str, str] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)  # Learned only after approval.

    def __post_init__(self):
        if ((self.local_action is None) == (self.planner is None)
                or (self.local_action and (self.proposal or self.web_query))
                or (self.proposal and self.web_query)):
            raise ValueError("La autorización debe corresponder a una sola operación.")

    @property
    def kind(self) -> Capability:
        if self.web_query:
            return "search"
        if isinstance(self.local_action, RoutineChange):
            return "routine"
        if isinstance(self.local_action, (DesktopStep, Workflow)):
            return "desktop"
        if self.local_action:
            return "launch"
        return "apply" if self.proposal else "send"

    def matches(self, request_id, message, decision, token):
        if message != self.message:
            return False
        return (
            self.request_id == request_id and token == self.token
            and decision in {self.kind, "cancel"}
        )

    def describe(self, provider) -> tuple[str, str]:
        if self.local_action:
            return self.local_action.describe()
        assert self.planner is not None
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
        if self.web_query:
            return (
                notice,
                f"Enviaré solo esta consulta a {self.planner.url} para buscar en internet, "
                "sin historial ni archivos. El proveedor puede realizar varias búsquedas "
                "y cobrar por el uso de la API.\n\n" + self.web_query,
            )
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


@dataclass(frozen=True)
class AliasQuestion:
    """A dictated launch waiting for the user to say which application they meant."""
    term: str
    message: str
    desktop_session: dict[str, str]
    aliases: dict[str, str] = field(default_factory=dict)


@dataclass
class Session:
    results: OrderedDict[str, Turn] = field(default_factory=OrderedDict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: Approval | None = None
    pending_alias: AliasQuestion | None = None
    resume_after: str | None = None


class ConversationStore:
    def __init__(self, provider: Any):
        self.provider = provider
        self.sessions: OrderedDict[str, Session] = OrderedDict()

    def manage_chats(self, request: ChatsRequest) -> dict:
        if request.action == "list":
            return {"chats": history.list_chats()}
        if request.action == "dismiss":
            # Hiding the panel drops its temporary context and any unanswered
            # permission. Never erase a saved transcript on window close.
            if request.source_id:
                self.sessions.pop(request.source_id, None)
            if request.chat_id in self.sessions:
                self.sessions[request.chat_id].pending = None
                self.sessions[request.chat_id].pending_alias = None
            return {}
        chat_id = request.source_id if request.action == "create" else request.chat_id
        session = self.sessions.get(chat_id) if chat_id else None
        if session and session.lock.locked():
            raise ProviderError("busy", "Espera a que termine la respuesta de este chat.")
        if request.action == "create":
            title = request.title.strip()
            if not title or (request.entries and not request.source_id):
                raise ProviderError("invalid_request", "Indica el nombre y origen del chat.")
            if request.source_id and not request.entries:
                raise ProviderError("invalid_request", "No hay mensajes con respuesta para guardar.")
            if session and session.pending:
                raise ProviderError("busy", "Completa la autorización antes de guardar el chat.")
            chat_id = history.create(
                title, request.entries, session.results if session else {},
                history.context_key(self.provider),
            )
            if request.source_id:
                self.sessions.pop(request.source_id, None)
        elif not chat_id:
            raise ProviderError("invalid_request", "Elige un chat guardado.")
        elif request.action == "delete":
            history.delete(chat_id)
            self.sessions.pop(chat_id, None)
            return {"chat_id": chat_id}
        elif session:
            # Opening a transcript never revives a pending permission.
            session.pending = None
            session.pending_alias = None
        return history.open_chat(chat_id)

    def _saved_turns(self, chat_id: str, after: str | None = None) -> OrderedDict[str, Turn]:
        key = history.context_key(self.provider)
        return OrderedDict(
            (row["turn_id"], Turn(row["question"], (row["answer"], "neutral", self.provider.name),
                                  row["context_key"] == key))
            for row in history.recent(chat_id, after)
        )

    def _session(self, session_id: str) -> Session:
        if session_id not in self.sessions:
            session = Session()
            if session_id.startswith("saved-"):
                session.results = self._saved_turns(session_id)
            if len(self.sessions) >= 32:
                oldest = next((key for key, s in self.sessions.items() if not s.lock.locked()), None)
                if oldest is None:
                    raise ProviderError("busy", "Todas las sesiones están ocupadas.")
                del self.sessions[oldest]
            self.sessions[session_id] = session
        self.sessions.move_to_end(session_id)
        return self.sessions[session_id]

    async def chat(
        self, session_id: str, request_id: str, message: str, *, voice: bool = False,
        approval_id: str | None = None, decision: str | None = None,
        resume_after: str | None = None, desktop_session: dict[str, str] | None = None,
    ) -> tuple[str, str, str] | Approval:
        if resume_after is not None and (decision or approval_id):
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

            conversational = not (decision or approval_id)
            if not conversational:
                if (not pending or (not pending.local_action and pending.planner is not self.provider.external)
                        or not pending.matches(request_id, message, decision, approval_id)):
                    raise ProviderError("approval_invalid", "Autorización inválida o vencida. Vuelve a solicitarla.")
                session.pending = None
                if decision == "cancel":
                    reply = ("Búsqueda cancelada. No envié tu consulta." if pending.web_query
                             else "Solicitud cancelada. No hice cambios.")
                    result = (reply, "neutral", self.provider.name)
                else:
                    with execution_event(request_id, pending.kind):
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
                session.resume_after = resume_after
                context = session.results
                if resume_after is not None:
                    if session_id.startswith("saved-"):
                        context = self._saved_turns(session_id, resume_after)
                    else:
                        while session.results and next(reversed(session.results)) != resume_after:
                            session.results.popitem()
                question, session.pending_alias = session.pending_alias, None
                result = None
                if question and resume_after is None:
                    result = await self._answer_alias(session, question, request_id, message)
                if result is None:
                    result = await self._route(
                        session_id, session, request_id, message, context, voice, desktop_session or {},
                    )
                if isinstance(result, Approval):
                    if self.sessions.get(session_id) is not session:
                        raise ProviderError("approval_invalid", "La sesión cambió.")
                    session.pending = result
                    return result
                conversational = result.conversational
                result = result.result

            if session_id.startswith("saved-") and self.sessions.get(session_id) is session:
                key = history.context_key(self.provider) if conversational else None
                try:
                    history.append(session_id, request_id, message, result[0], session.resume_after, key)
                    if session.resume_after is not None:
                        session.results = self._saved_turns(session_id)
                except ProviderError as exc:
                    # An approved action may already have run. Never suggest retrying it.
                    result = (result[0] + "\n\n" + exc.message, result[1], result[2])
            session.results[request_id] = Turn(message, result, conversational)
            if len(session.results) > 10:
                session.results.popitem(last=False)
            return result

    async def _answer_alias(self, session, question, request_id, message) -> Turn | Approval | None:
        """Handle the reply to «¿A qué aplicación te refieres?». None means it was not a reply."""
        if normalize(message).strip("¿?¡!., ") in {"cancelar", "cancela", "no", "ninguna", "olvidalo"}:
            return Turn(message, ("De acuerdo, no abrí nada.", "neutral", self.provider.name), False)
        try:
            catalog = await asyncio.to_thread(system_catalog)
            app = await asyncio.to_thread(resolve_app_answer, catalog, message)
            if app is None:
                return None
            aliases = {**question.aliases, question.term: app.desktop.stem}
            action = await parse_launch(
                question.message, voice=True, catalog=catalog, confirmed=aliases,
            )
        except UnknownAppError as exc:
            session.pending_alias = AliasQuestion(
                exc.term, question.message, question.desktop_session, aliases,
            )
            return Turn(message, (str(exc), "neutral", self.provider.name), False)
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc
        return Approval(
            request_id, message, local_action=action,
            desktop_session=question.desktop_session, aliases=aliases,
        )

    async def _route(self, session_id, session, request_id, message, context, voice,
                     desktop_session) -> Turn | Approval:
        if isinstance(self.provider, RoutedProvider):
            query = search_query(message)
            if query:
                return Approval(request_id, message, self.provider.require_external(), web_query=query)
            try:
                action = await parse_workflow(message, voice=voice) or parse_desktop(message)
                if not action:
                    try:
                        action = await parse_launch(message, voice=voice)
                    except UnknownAppError as exc:  # Only raised for dictation.
                        session.pending_alias = AliasQuestion(exc.term, message, desktop_session)
                        return Turn(message, (str(exc), "neutral", self.provider.name), False)
            except AppError as exc:
                raise ProviderError("app_error", str(exc)) from exc
            if self.sessions.get(session_id) is not session:
                raise ProviderError("approval_invalid", "La sesión cambió.")
            if isinstance(action, str):  # Local routine listing, never context for the model.
                return Turn(message, (action, "neutral", self.provider.name), False)
            # Voice does not identify the speaker, so a dictated routine asks each time.
            if isinstance(action, Workflow) and not voice:
                # Only the local registry returns a previously authorized Workflow.
                with execution_event(request_id, "routine"):
                    result = await self._apply_local(action, desktop_session)
                return Turn(message, result, False)
            if action:
                return Approval(
                    request_id, message, local_action=action, desktop_session=desktop_session,
                )
            planner = self.provider.planner(message)
            if planner:
                return Approval(request_id, message, planner)
        turns = []
        for turn in context.values():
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
            self.provider.require_external()
            return Approval(request_id, message, planner, local_timeout=True)
        return Turn(message, (reply, emotion, source), True)

    async def _apply_local(self, action, desktop_session=None):
        try:
            if isinstance(action, (Launch, LaunchGroup, DesktopStep, Workflow)):
                reply = await asyncio.to_thread(
                    action.apply, session_environment=desktop_session or {},
                )
            else:
                reply = await asyncio.to_thread(action.apply)
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc
        return reply, "neutral", self.provider.name

    async def _complete(self, provider, turns, **kwargs):
        try:
            async with asyncio.timeout(OLLAMA_TIMEOUT if provider.name == "ollama" else API_TIMEOUT):
                return await provider.complete(turns, **kwargs)
        except TimeoutError as exc:
            raise ProviderError("timeout", "Se agotó el tiempo de respuesta. Vuelve a intentarlo.") from exc

    async def _approved(self, pending: Approval, request_id: str):
        if pending.local_action:
            reply, emotion, source = await self._apply_local(pending.local_action, pending.desktop_session)
            try:
                for alias, desktop_id in pending.aliases.items():
                    await asyncio.to_thread(learn_alias, alias, desktop_id)
            except AppError as exc:
                # The application was already opened. Never report that as a failure.
                reply += f"\n\n{exc}"
            return reply, emotion, source
        assert pending.planner is not None
        if pending.web_query:
            # Search output is display-only: never pass it through the file action parser.
            answer = await web_search(pending.planner, pending.web_query)
            return answer, "neutral", pending.planner.name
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
        if session_id.startswith("saved-"):
            history.clear(session_id)
        self.sessions.pop(session_id, None)
