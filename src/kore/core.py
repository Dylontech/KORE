import asyncio
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from typing import Any

from . import browser, delegate, history, memory, pages, personality, screen, tools
from .apps import (
    AppError,
    Launch,
    LaunchGroup,
    SiteLaunch,
    UnknownAppError,
    learn_alias,
    parse_site_search,
    resolve_app_answer,
    system_catalog,
)
from .assistant import Assistant
from .catalog import normalize
from .commands import CommandAction, parse_command
from .config import API_TIMEOUT, TASK_TIMEOUT, load_memory_sharing
from .contracts import ChatsRequest
from .controls import ControlQuery, ControlStep, parse_control
from .files import Proposal, file_errors, parse_action
from .hyprland import DesktopStep, LaunchAt, WindowStep, parse_desktop, parse_open
from .modes import LeaveMode, Mode, ModeChange, parse_mode
from .observability import execution_event
from .policy import Capability
from .providers import (
    ADVANCED_PROMPT,
    SCREEN_PROMPT,
    SYSTEM_PROMPT,
    ExternalProvider,
    OnEvent,
    ProviderError,
    RejectedError,
    RoutedProvider,
)
from .reminders import Draft
from .web import SOURCES, WebSearch, search_query, web_search
from .whatsapp import SendMessage
from .whatsapp_commands import Compose
from .workflows import RoutineChange, Workflow, parse_workflow

_ACTION_TIME = 100  # Seconds a step may need: a command waits 45 and several launches a bit more.


@dataclass
class Job:
    """A message the API is answering with tools, and what later turns must know about it."""
    task: tools.Task
    shared: bool  # The API is the one of the chat.
    used: frozenset = frozenset()
    sources: frozenset = frozenset()
    found: list = field(default_factory=list)

    @property
    def untrusted(self) -> bool:
        """The API has read text that others may have written: it must not run a command alone."""
        return self.task.untrusted or not tools.UNTRUSTED.isdisjoint(self.sources)

    @property
    def sensitive(self) -> bool:
        """It may also be private, so a web search could take it out. A page that was found is not."""
        return self.task.output or not (tools.UNTRUSTED - {"web"}).isdisjoint(self.sources | set(self.task.consulted))

    @property
    def looked_up(self) -> frozenset:
        """What must stay allowed for the answer to be context again. The memories are tracked one by one instead:
        a source would drop answers that are still valid."""
        return frozenset(self.sources | (set(self.task.consulted) - {"memories"})
                         | ({"actions"} if self.task.output else set()))

    @property
    def private(self) -> bool:
        return bool(self.found or self.task.memories or self.looked_up - {"web"})


@dataclass(frozen=True)
class Approval:
    request_id: str
    message: str
    proposal: Proposal | None = None
    model: str = ""  # Who wrote the proposal.
    local_action: (Launch | LaunchGroup | LaunchAt | DesktopStep | WindowStep | ControlStep | RoutineChange | Workflow
                   | Mode | ModeChange | LeaveMode | pages.PageStep | CommandAction | SendMessage | delegate.AgentOrder
                   | Draft | WebSearch | screen.ScreenView | None) = None
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    expires: float = field(default_factory=lambda: time.monotonic() + 300)
    desktop_session: dict[str, str] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)  # Learned only after approval.
    job: Job | None = field(default=None, repr=False, compare=False)  # Continues after the decision.
    untrusted: bool = False  # Proposed after reading what others may have written.

    def __post_init__(self):
        if (self.local_action is None) == (self.proposal is None):
            raise ValueError("La autorización debe corresponder a una sola operación.")

    @property
    def kind(self) -> Capability:
        if isinstance(self.local_action, (RoutineChange, ModeChange)):
            return "routine"
        if isinstance(self.local_action, CommandAction):
            return "command"
        if isinstance(self.local_action, SendMessage):
            return "message"
        if isinstance(self.local_action, delegate.AgentOrder):
            return "agent"
        if isinstance(self.local_action, Draft):
            return "reminder"
        if isinstance(self.local_action, WebSearch):
            return "search"
        if isinstance(self.local_action, screen.ScreenView):
            return "view"
        if isinstance(self.local_action, (DesktopStep, WindowStep, ControlStep, pages.PageStep, Workflow, Mode, LeaveMode)):
            return "desktop"
        if self.local_action:
            return "launch"
        return "apply"

    @property
    def needs_consent(self) -> bool:
        """What still asks in sudo-only mode: root, speaking for the user, serious buttons, other agents,
        the screen, lasting permissions, and what someone else may have suggested."""
        if self.untrusted:
            return True
        if isinstance(self.local_action, CommandAction):
            return self.local_action.elevated
        if isinstance(self.local_action, pages.PageStep):
            return self.local_action.serious
        return isinstance(self.local_action, (RoutineChange, ModeChange, SendMessage, delegate.AgentOrder, screen.ScreenView))

    def matches(self, request_id, message, decision, token):
        if message != self.message:
            return False
        return (
            self.request_id == request_id and token == self.token
            and (decision in {self.kind, "cancel"}
                 or (decision == "view_always" and self.kind == "view" and self.local_action.lasting))
        )

    def describe(self) -> tuple[str, str]:
        if self.local_action:
            reason, scope = self.local_action.describe()
        else:
            assert self.proposal is not None
            reason, scope = f"Propuesta de {self.model}. ¿Autorizas este cambio local?", self.proposal.preview()
        if self.kind == "view":
            scope += f"\n\nSe enviará a {self.model}. Kore no guarda la imagen."
        if self.job:
            scope += f"\n\nPaso {len(self.job.task.done) + 1} de una tarea que propone {self.model}."
            if self.kind == "command":
                scope += " La salida del comando se enviará a esa API para continuar."
            if self.job.task.done:
                scope += "\n\nAntes:\n" + "\n".join(f"- {line}" for line in self.job.task.done)
        return reason, scope


@dataclass(frozen=True)
class Turn:
    message: str
    result: tuple[str, str, str]
    conversational: bool
    private: bool = False  # Personal data or command output.
    silent: bool = False  # Kore is about to speak about it by other means.
    # Number and version of every memory behind the answer, also through earlier turns.
    memories: frozenset[tuple[int, int]] = frozenset()
    shared: tuple[int, ...] = ()  # Those sent with this very message.
    sources: frozenset[str] = frozenset()  # What was looked up for the answer, also through earlier turns.
    consulted: tuple[str, ...] = ()  # Only for this very message.


@dataclass(frozen=True)
class AliasQuestion:
    """A dictated launch waiting for the user to say which application they meant."""
    term: str
    message: str
    desktop_session: dict[str, str]
    request_id: str  # The turn that asked.
    options: tuple[tuple[str, str], ...]
    suggested: int
    aliases: dict[str, str] = field(default_factory=dict)
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))


@dataclass
class Thinking:
    """A wait for the API, the only part of a request that the user can stop."""
    request_id: str
    task: asyncio.Future
    stopped: bool = False


@dataclass
class Session:
    results: OrderedDict[str, Turn] = field(default_factory=OrderedDict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending: Approval | None = None
    pending_alias: AliasQuestion | None = None
    resume_after: str | None = None
    thinking: Thinking | None = None
    on_event: OnEvent | None = None  # Follows the answer of the current request, if the client wants it.
    memo: dict = field(default_factory=dict)  # Follow-ups of the assistant's own commands.


class ConversationStore:
    def __init__(self, provider: Any, *, sudo_only: bool = False):
        self.provider = provider
        self.sudo_only = sudo_only
        self.assistant = Assistant(provider)
        self.sessions: OrderedDict[str, Session] = OrderedDict()
        self.assistant.whatsapp.forgotten = self._forget_whatsapp

    def _forget_whatsapp(self) -> None:
        """Lists, questions and messages to send belong to an account that is gone."""
        self.assistant.notices.clear()
        self.assistant.windows.clear()
        self.assistant.voice.stop()
        for session_id, session in self.sessions.items():
            session.memo.pop("whatsapp", None)
            session.memo.pop("whatsapp_ask", None)
            session.memo.pop("whatsapp_text", None)
            if session.pending and session.pending.kind == "message":
                self._drop(session_id, session)

    def manage_chats(self, request: ChatsRequest) -> dict:
        if request.action == "list":
            return {"chats": history.list_chats()}
        if request.action == "dismiss":
            # Hiding the panel drops its temporary context and any unanswered
            # permission. Never erase a saved transcript on window close.
            if request.source_id:
                self.sessions.pop(request.source_id, None)
            if request.chat_id in self.sessions:
                self._drop(request.chat_id, self.sessions[request.chat_id])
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
            self._drop(chat_id, session)
            session.pending_alias = None
        return history.open_chat(chat_id)

    def _saved_turns(self, chat_id: str, after: str | None = None) -> OrderedDict[str, Turn]:
        key, used = history.context_key(self.provider), history.used(chat_id)
        sources = history.sources(chat_id)
        return OrderedDict(
            (row["turn_id"], Turn(row["question"], (row["answer"], "neutral", self.provider.name),
                                  row["context_key"] == key, row["context_key"] != key,
                                  memories=used.get(row["turn_id"], frozenset()),
                                  sources=sources.get(row["turn_id"], frozenset())))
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

    def question(self, session_id: str, request_id: str) -> dict | None:
        """The options the panel can show inside the reply of that turn."""
        session = self.sessions.get(session_id)
        asked = session.pending_alias if session else None
        if not asked or asked.request_id != request_id:
            return None
        return {"id": asked.token, "suggested": asked.suggested,
                "options": [{"id": key, "label": label} for key, label in asked.options]}

    def private(self, session_id: str, request_id: str) -> bool:
        session = self.sessions.get(session_id)
        turn = session.results.get(request_id) if session else None
        return turn is None or turn.private

    def memories(self, session_id: str, request_id: str) -> list[int]:
        session = self.sessions.get(session_id)
        turn = session.results.get(request_id) if session else None
        return list(turn.shared) if turn else []

    def consulted(self, session_id: str, request_id: str) -> list[str]:
        session = self.sessions.get(session_id)
        turn = session.results.get(request_id) if session else None
        return list(turn.consulted) if turn else []

    def stop(self, session_id: str, request_id: str) -> bool:
        """Stop waiting for the API. An action that already started is never interrupted."""
        session = self.sessions.get(session_id)
        thinking = session.thinking if session else None
        if not thinking or thinking.request_id != request_id:
            return False
        thinking.stopped = thinking.task.cancel()
        return thinking.stopped

    def silent(self, session_id: str, request_id: str) -> bool:
        session = self.sessions.get(session_id)
        turn = session.results.get(request_id) if session else None
        return turn is not None and turn.silent

    async def chat(
        self, session_id: str, request_id: str, message: str, *, voice: bool = False,
        approval_id: str | None = None, decision: str | None = None,
        resume_after: str | None = None, desktop_session: dict[str, str] | None = None,
        question_id: str | None = None, answer: str | None = None, on_event: OnEvent | None = None,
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
        deadline = asyncio.get_running_loop().time() + TASK_TIMEOUT
        async with session.lock:
            session.on_event = on_event
            pending = session.pending
            if pending and (pending.expires <= time.monotonic()
                            or (pending.request_id != request_id and not (decision or approval_id))):
                self._drop(session_id, session)
                pending = None
                if request_id in session.results and session.results[request_id].message == message:
                    return session.results[request_id].result  # Its first steps already ran.
            if pending and pending.request_id == request_id and pending.message != message:
                raise ProviderError("request_conflict", "El mensaje de la solicitud cambió.")

            if question_id or answer:
                asked = session.pending_alias
                if (not asked or asked.token != question_id or decision or approval_id or resume_after is not None
                        or answer not in {key for key, _ in asked.options}):
                    raise ProviderError("approval_invalid", "La pregunta ya no está vigente. Repite tu petición.")

            private, turn = False, None
            if decision or approval_id:
                if not pending or not pending.matches(request_id, message, decision, approval_id):
                    raise ProviderError("approval_invalid", "Autorización inválida o vencida. Vuelve a solicitarla.")
                session.pending = None
                private = pending.kind in {"command", "message"} and decision != "cancel"
                if decision == "cancel" and pending.job and pending.job.task.done:
                    turn = self._partial(message, pending.job, "Cancelaste el siguiente paso.")
                    result = turn.result
                elif decision != "cancel" and pending.job:
                    try:
                        await self._perform(session, pending, deadline)
                    except ProviderError as exc:
                        turn = self._failed(message, pending.job, exc)
                    if self.sessions.get(session_id) is not session:
                        raise ProviderError("approval_invalid", "La sesión cambió.")
                    turn = turn or await self._continue(session, request_id, message, pending.job,
                                                        pending.desktop_session, deadline)
                    if self.sessions.get(session_id) is not session:
                        raise ProviderError("approval_invalid", "La sesión cambió.")
                    if isinstance(turn, Approval):
                        session.pending = turn
                        return turn
                    result = turn.result
                elif decision != "cancel" and pending.kind == "view":
                    if decision == "view_always":
                        try:
                            await asyncio.to_thread(screen.allow, pending.local_action)
                        except AppError as exc:
                            raise ProviderError("app_error", str(exc)) from exc
                    context = (self._saved_turns(session_id, session.resume_after)
                               if session_id.startswith("saved-") and session.resume_after is not None else session.results)
                    turn = await self._see(session, request_id, message, context, pending.local_action)
                    if self.sessions.get(session_id) is not session:
                        raise ProviderError("approval_invalid", "La sesión cambió.")
                    result = turn.result
                elif decision == "cancel":
                    result = ("Solicitud cancelada. No hice cambios.", "neutral", self.provider.name)
                else:
                    with execution_event(request_id, pending.kind):
                        result = await self._approved(pending)
                    if self.sessions.get(session_id) is not session:
                        raise ProviderError("approval_invalid", "La sesión cambió.")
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
                    result = await self._answer_alias(session, question, request_id, message, answer)
                if result is None:
                    result = await self._route(
                        session_id, session, request_id, message, context, voice, desktop_session or {}, deadline,
                    )
                if isinstance(result, Approval):
                    if self.sessions.get(session_id) is not session:
                        raise ProviderError("approval_invalid", "La sesión cambió.")
                    if not self.sudo_only or result.needs_consent or result.job:  # A task already decided to ask.
                        session.pending = result
                        if result.kind == "view":  # The picture does not wait longer than its permission.
                            asyncio.get_running_loop().call_later(
                                max(0, result.expires - time.monotonic()), self._forget_view, session, result)
                        return result
                    with execution_event(request_id, result.kind):
                        result = Turn(message, await self._approved(result), False, result.kind == "command")
                turn, result = result, result.result

            return self._record(session_id, session, request_id, turn or Turn(message, result, False, private))

    def _record(self, session_id, session, request_id, turn: Turn) -> tuple[str, str, str]:
        result = turn.result
        if session_id.startswith("saved-") and self.sessions.get(session_id) is session:
            key = history.context_key(self.provider) if turn.conversational else None
            try:
                history.append(session_id, request_id, turn.message, result[0], session.resume_after, key,
                               turn.memories, turn.sources)
                if session.resume_after is not None:
                    session.results = self._saved_turns(session_id)
            except ProviderError as exc:
                # An approved action may already have run. Never suggest retrying it.
                result = (result[0] + "\n\n" + exc.message, result[1], result[2])
        session.results[request_id] = replace(turn, result=result)
        if len(session.results) > 10:
            session.results.popitem(last=False)
        return result

    def _drop(self, session_id, session) -> None:
        """Forget a pending permission. The steps before it are kept, so that a retry cannot repeat them."""
        pending, session.pending = session.pending, None
        if pending and pending.job and pending.job.task.done:
            self._record(session_id, session, pending.request_id,
                         self._partial(pending.message, pending.job, "El siguiente paso se quedó sin autorizar."))

    @staticmethod
    def _forget_view(session, approval) -> None:
        if session.pending is approval:
            session.pending = None

    async def _see(self, session, request_id, message, context, view: screen.ScreenView) -> Turn:
        """Answer about the picture without tools: nothing written on the screen can act."""
        api = self.provider.chat
        turns, used, sources = await asyncio.to_thread(self._turns, context)
        try:
            with execution_event(request_id, "view"):
                reply, emotion = await self._wait(session, request_id, api.complete(
                    [*turns, {"role": "user", "content": message}], image=view.image,
                    prompt=SCREEN_PROMPT + personality.load().prompt(name=True), **self._live(session, lambda: True)))
        except RejectedError as exc:
            raise ProviderError(exc.code, f"La API rechazó la imagen. Puede que {api.model} no admita imágenes: "
                                "prueba otro modelo en ⚙ → Chat.") from exc
        return Turn(message, (reply, emotion, api.name), True, True, memories=used,
                    sources=sources | {"screen"}, consulted=("screen",))

    @staticmethod
    def _ask_app(term, message, desktop_session, request_id, catalog, aliases=None) -> AliasQuestion:
        options, suggested = catalog.choices(term)
        return AliasQuestion(term, message, desktop_session, request_id, options, suggested, aliases or {})

    async def _answer_alias(self, session, question, request_id, message, answer) -> Turn | Approval | None:
        """Handle the reply to «¿A qué aplicación te refieres?». None means it was not a reply."""
        if not answer and normalize(message).strip("¿?¡!., ") in {"cancelar", "cancela", "no", "ninguna", "olvidalo"}:
            return Turn(message, ("De acuerdo, no abrí nada.", "neutral", self.provider.name), False)
        try:
            catalog = await asyncio.to_thread(system_catalog)
            if answer:
                app = catalog.entries.get(answer)
                if app is None:
                    raise AppError("Esa aplicación ya no está instalada. Repite tu petición.")
            else:
                app = await asyncio.to_thread(resolve_app_answer, catalog, message)
            if app is None:
                name = normalize(message).strip("¿?¡!., ")
                if not catalog.containing(name):
                    return None
                # Part of a name: offer the matches instead of sending it to the chat.
                session.pending_alias = replace(
                    question, request_id=request_id, token=secrets.token_urlsafe(24),
                    **dict(zip(("options", "suggested"), catalog.choices(name), strict=True)),
                )
                return Turn(message, (f"¿Cuál de estas es «{question.term}»?", "neutral", self.provider.name), False)
            aliases = {**question.aliases, question.term: app.desktop.stem}
            action = await parse_open(
                question.message, voice=True, catalog=catalog, confirmed=aliases,
            )
        except UnknownAppError as exc:
            session.pending_alias = self._ask_app(
                exc.term, question.message, question.desktop_session, request_id, catalog, aliases,
            )
            return Turn(message, (str(exc), "neutral", self.provider.name), False)
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc
        return Approval(
            request_id, message, local_action=action,
            desktop_session=question.desktop_session, aliases=aliases,
        )

    async def _route(self, session_id, session, request_id, message, context, voice,
                     desktop_session, deadline) -> Turn | Approval:
        if "whatsapp_text" not in session.memo:  # There, the whole message is the text to send.
            try:
                task = await asyncio.to_thread(delegate.parse, message, voice=voice)
                if isinstance(task, delegate.StopTask):
                    runner = self.assistant.agents
                    task = await (runner.tests if task.tests else runner).stop(task.number)
            except AppError as exc:
                raise ProviderError("app_error", str(exc)) from exc
            if task is not None:
                for asked in ("reminder", "whatsapp_ask", "forget"):  # Any other message drops the question.
                    session.memo.pop(asked, None)
                if isinstance(task, str):
                    return Turn(message, (task, "neutral", self.provider.name), False, True)
                return Approval(request_id, message, local_action=task)
        # First: «busca correos» is not a web search and «programa una alarma» is not code.
        reply = await self.assistant.handle(session.memo, message, voice=voice)
        if isinstance(reply, SendMessage):
            return Approval(request_id, message, local_action=reply)
        if isinstance(reply, Compose):
            self.assistant.voice.compose(reply)
            return Turn(message, ("Te pregunto en voz alta.", "neutral", self.provider.name), False, True, True)
        if reply is not None:
            return Turn(message, (reply, "neutral", self.provider.name), False, True)
        api = getattr(self.provider, "chat", None)
        allowed = await asyncio.to_thread(tools.enabled) if isinstance(api, ExternalProvider) else ()
        if isinstance(self.provider, RoutedProvider):
            if target := screen.parse(message):
                if not isinstance(api, ExternalProvider):
                    raise ProviderError("external_not_configured", "Para mirar la pantalla, configura una API en ⚙ → Chat.")
                try:
                    view = await asyncio.to_thread(screen.capture, target, desktop_session)
                    free = await asyncio.to_thread(lambda: bool(view and view.allowed))
                except AppError as exc:
                    raise ProviderError("app_error", str(exc)) from exc
                if free:
                    return await self._see(session, request_id, message, context, view)
                if view:
                    return Approval(request_id, message, local_action=view, model=f"{api.name} · {api.model}")
            try:
                if (reply := await asyncio.to_thread(browser.obey, message)) is not None:
                    return Turn(message, (reply, "neutral", self.provider.name), False)
                if page := await asyncio.to_thread(pages.parse, message, lambda name: system_catalog().exact(name)):
                    page = await asyncio.to_thread(page.prepare)
                    return Approval(request_id, message, local_action=page, desktop_session=desktop_session)
                if search := await parse_site_search(message):
                    return Approval(request_id, message, local_action=search, desktop_session=desktop_session)
            except AppError as exc:
                raise ProviderError("app_error", str(exc)) from exc
            query = search_query(message)
            if query:
                searcher = self.provider.require_external()
                with execution_event(request_id, "search"):
                    # Search output is display-only: never pass it through the file action parser.
                    answer = await self._wait(session, request_id, web_search(searcher, query))
                return Turn(message, (answer, "neutral", searcher.name), False)
            try:
                action = await parse_mode(message, voice=voice) or await parse_workflow(message, voice=voice)
            except AppError as exc:
                raise ProviderError("app_error", str(exc)) from exc
            try:
                action = action or parse_desktop(message) or parse_control(message)
                if not action:
                    try:
                        action = await parse_open(message, voice=voice)
                    except UnknownAppError as exc:  # Only raised for dictation.
                        catalog = await asyncio.to_thread(system_catalog)
                        session.pending_alias = self._ask_app(
                            exc.term, message, desktop_session, request_id, catalog,
                        )
                        return Turn(message, (str(exc), "neutral", self.provider.name), False)
            except AppError as exc:
                # «Abre Steam y baja el volumen» is more than one local order.
                if "actions" not in allowed:
                    raise ProviderError("app_error", str(exc)) from exc
            if self.sessions.get(session_id) is not session:
                raise ProviderError("approval_invalid", "La sesión cambió.")
            if isinstance(action, str):  # Local routine listing, never context for the model.
                return Turn(message, (action, "neutral", self.provider.name), False)
            if isinstance(action, ControlQuery):
                try:
                    reply = await asyncio.to_thread(action.read, desktop_session)
                except AppError as exc:
                    raise ProviderError("app_error", str(exc)) from exc
                return Turn(message, (reply, "neutral", self.provider.name), False)
            # Voice does not identify the speaker, so a dictated routine or mode asks each time.
            if isinstance(action, (Workflow, Mode, LeaveMode)) and not voice:
                # Only the local registries return a previously authorized one.
                with execution_event(request_id, "routine"):
                    result = await self._apply_local(action, desktop_session)
                return Turn(message, result, False)
            if action:
                return Approval(
                    request_id, message, local_action=action, desktop_session=desktop_session,
                )
            planner = self.provider.planner(message)
            if planner and "actions" in allowed:
                try:
                    return await self._start(session, request_id, message, context, desktop_session, deadline,
                                             planner, allowed)
                except RejectedError:
                    pass  # A model without tools still proposes one operation.
            if planner:
                with execution_event(request_id, "advanced"):
                    return await self._advanced(session, planner, context, request_id, message, desktop_session)
        found = await asyncio.to_thread(self._related, message)
        added = ""
        if isinstance(api, ExternalProvider):
            added = personality.load().prompt(name=True) + (memory.prompt(found) if found else "")
        if allowed:
            try:
                return await self._start(session, request_id, message, context, desktop_session, deadline,
                                         api, allowed, added, found)
            except RejectedError:
                pass  # Not every model accepts tools: the chat must still answer.
        turns, used, sources = await asyncio.to_thread(self._turns, context)
        extra = {"prompt": SYSTEM_PROMPT + added} if added else {}
        if isinstance(api, ExternalProvider):
            extra |= self._live(session, lambda: bool(found or sources - {"web"}))
        reply, emotion = await self._wait(session, request_id, self.provider.complete(
            [*turns, {"role": "user", "content": message}], **extra))
        return Turn(message, (reply, emotion, self.provider.name), True, bool(found or sources - {"web"}),
                    memories=used | {(item.id, item.updated) for item in found},
                    shared=tuple(item.id for item in found), sources=sources)

    async def _start(self, session, request_id, message, context, desktop_session, deadline,
                     api, allowed, added=None, found=()) -> Turn | Approval:
        """Answer with tools. Raises RejectedError only when the API refused them and nothing was done."""
        chat = self.provider.chat
        # A different API only receives this message: no conversation and nothing to look up.
        shared = (chat.name, getattr(chat, "url", None)) == (api.name, api.url)
        turns, used, sources = [], frozenset(), frozenset()
        if shared:
            turns, used, sources = await asyncio.to_thread(self._turns, context)
        else:
            allowed = tuple(source for source in allowed if source in {"actions", "web"})
        if added is None:
            added = personality.load().prompt()
        task = tools.Task(api, [*turns, {"role": "user", "content": message}], allowed, added,
                          request_id, desktop_session, self.assistant.whatsapp.state == "open")
        return await self._continue(session, request_id, message, Job(task, shared, used, sources, list(found)),
                                    desktop_session, deadline)

    async def _continue(self, session, request_id, message, job, desktop_session, deadline) -> Turn | Approval:
        """Work until the API answers or a step needs permission."""
        task, clock = job.task, asyncio.get_running_loop().time
        while True:
            try:
                step = await self._wait(session, request_id, task.advance(**self._live(session, lambda: job.private)),
                                        limit=min(API_TIMEOUT, deadline - clock()))
            except ProviderError as exc:
                return self._failed(message, job, exc)
            if isinstance(step, str):
                return self._answered(message, job, step)
            local = {"proposal": step} if isinstance(step, Proposal) else {"local_action": step}
            approval = Approval(request_id, message, model=f"{task.api.name} · {task.api.model}",
                                desktop_session=desktop_session, job=job, **local)
            if self._must_ask(approval):
                return approval
            if deadline - clock() < _ACTION_TIME:
                if not task.done:
                    raise ProviderError("timeout", "Se agotó el tiempo de respuesta. Vuelve a intentarlo.")
                return self._partial(message, job, "Se agotó el tiempo de esta tarea.")
            try:
                await self._perform(session, approval, deadline)
            except ProviderError as exc:
                return self._failed(message, job, exc)

    def _must_ask(self, approval: Approval) -> bool:
        job, step = approval.job, approval.local_action
        if isinstance(step, WebSearch):  # Allowed beforehand, unless it may carry private data.
            return job.sensitive
        if isinstance(step, Draft):  # As when the user says it, unless someone else may have suggested it.
            return job.untrusted
        return (not self.sudo_only or approval.needs_consent
                # A search also sends text out.
                or (job.untrusted and (approval.kind in {"command", "apply"} or isinstance(step, SiteLaunch))))

    def _failed(self, message, job, exc: ProviderError) -> Turn:
        """Once a step ran, an error would offer to repeat it."""
        if not job.task.done:
            raise exc
        return self._partial(message, job, "Detuviste la tarea." if exc.code == "cancelled" else exc.message)

    @staticmethod
    def _live(session, private) -> dict:
        """Says with each piece of the answer whether it may carry personal data at that moment."""
        on_event = session.on_event
        return {"on_event": lambda event: on_event({**event, "private": private()})} if on_event else {}

    async def _perform(self, session, approval: Approval, deadline) -> None:
        """Run one step. The API learns the result, also when it fails. Only a search can be stopped."""
        task, step = approval.job.task, approval.local_action
        try:
            with execution_event(approval.request_id, approval.kind):
                if isinstance(step, WebSearch):
                    left = deadline - asyncio.get_running_loop().time()
                    reply = await self._wait(session, approval.request_id, web_search(
                        self.provider.require_external(), step.query), limit=min(API_TIMEOUT, left))
                else:
                    reply = (await self._approved(approval, wait=task.launched))[0]
        except ProviderError as exc:
            if exc.code == "cancelled":
                raise
            task.finish(approval.kind, exc.message, failed=True)
        else:
            command = approval.local_action.command if approval.kind == "command" else ""
            task.finish(approval.kind, reply, command=command)

    def _answered(self, message, job, text, *, conversational=True) -> Turn:
        task = job.task
        if task.done:  # From the results, not from what the model says it did.
            text += "\n\nPasos realizados:\n" + "\n".join(f"- {line}" for line in task.done)
        if task.references:
            text += SOURCES + "\n".join(f"[{i}] {title}\n{url}" for i, (title, url) in enumerate(task.references, 1))
        found = [*job.found, *(item for item in task.memories.values() if item not in job.found)]
        return Turn(message, (text, task.emotion, task.api.name), job.shared and conversational, job.private,
                    memories=job.used | {(item.id, item.updated) for item in found},
                    shared=tuple(item.id for item in found), sources=job.looked_up,
                    consulted=tuple(task.consulted))

    def _partial(self, message, job, reason) -> Turn:
        return self._answered(message, job, f"{reason} La tarea quedó sin terminar.", conversational=False)

    def _related(self, message: str) -> list[memory.Memory]:
        """Only the chat API receives memories: never the one that proposes commands nor a search."""
        if not isinstance(getattr(self.provider, "chat", None), ExternalProvider) or not load_memory_sharing():
            return []
        try:
            return memory.related(message)
        except memory.MemoryStoreError:
            return []  # The chat must still answer.

    @staticmethod
    def _turns(context) -> tuple[list[dict[str, str]], frozenset, frozenset]:
        """What the API may see again, and the memories and lookups behind it."""
        turns, used, sources = [], frozenset(), frozenset()
        # A look at the screen was allowed on its own: no setting takes it back.
        allowed = {"screen", *tools.enabled()} if any(turn.sources for turn in context.values()) else set()
        known = frozenset().union(*(turn.memories for turn in context.values()))
        valid = memory.current(known) if known and load_memory_sharing() else set()
        for turn in context.values():
            # Never leak rejected messages or local file paths to a later chat API.
            # An answer that used a memory is gone with it, or with its correction.
            if turn.conversational and turn.memories <= valid and turn.sources <= allowed:
                used |= turn.memories
                sources |= turn.sources
                turns.append({"role": "user", "content": turn.message})
                turns.append({"role": "assistant", "content": turn.result[0]})
        return turns, used, sources

    async def _advanced(self, session, planner, context, request_id, message, desktop_session) -> Turn | Approval:
        chat = self.provider.chat
        # A different API only receives this message, never the conversation.
        shared = (chat.name, getattr(chat, "url", None)) == (planner.name, planner.url)
        turns, used, sources = (await asyncio.to_thread(self._turns, context) if shared
                                else ([], frozenset(), frozenset()))
        reply, emotion = await self._wait(session, request_id, planner.complete(
            [*turns, {"role": "user", "content": message}], prompt=ADVANCED_PROMPT + personality.load().prompt()))
        untrusted = not tools.UNTRUSTED.isdisjoint(sources)
        try:
            command = parse_command(reply)
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc
        if command:
            return Approval(request_id, message, local_action=command, desktop_session=desktop_session, untrusted=untrusted)
        with file_errors():
            action = parse_action(reply)
            if not action:
                return Turn(message, (reply, emotion, planner.name), shared, bool(sources - {"web"}),
                            memories=used, sources=sources)
            proposal = await asyncio.to_thread(Proposal.prepare, action)
        return Approval(request_id, message, proposal, f"{planner.name} · {planner.model}", untrusted=untrusted)

    async def _apply_local(self, action, desktop_session=None, wait=False):
        try:
            if wait and isinstance(action, (DesktopStep, WindowStep)):  # For the window of a program just opened.
                reply = await asyncio.to_thread(action.apply, wait=True, session_environment=desktop_session or {})
            elif isinstance(action, (Launch, LaunchGroup, LaunchAt, DesktopStep, WindowStep, ControlStep,
                                     pages.PageStep, Workflow, Mode, LeaveMode, CommandAction)):
                reply = await asyncio.to_thread(
                    action.apply, session_environment=desktop_session or {},
                )
            else:
                reply = await asyncio.to_thread(action.apply)
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc
        return reply, "neutral", self.provider.name

    @staticmethod
    async def _wait(session, request_id, work, limit=API_TIMEOUT):
        """Wait for the API within the time of one answer, unless the user stops it."""
        session.thinking = thinking = Thinking(request_id, asyncio.ensure_future(work))
        try:
            async with asyncio.timeout(limit):
                return await thinking.task
        except TimeoutError as exc:
            raise ProviderError("timeout", "Se agotó el tiempo de respuesta. Vuelve a intentarlo.") from exc
        except asyncio.CancelledError:
            if not thinking.stopped:
                raise  # The service is closing.
            raise ProviderError("cancelled", "Detuviste la respuesta. No hice cambios.") from None
        finally:
            session.thinking = None

    async def _approved(self, pending: Approval, wait: bool = False):
        if isinstance(pending.local_action, SendMessage):
            reply = await self.assistant.whatsapp.send(pending.local_action)
            return reply, "neutral", self.provider.name
        if isinstance(pending.local_action, Draft):
            return await self.assistant.create(pending.local_action), "neutral", self.provider.name
        if isinstance(pending.local_action, delegate.AgentOrder):
            try:
                reply = await self.assistant.agents.approve(pending.local_action)
            except AppError as exc:
                raise ProviderError("app_error", str(exc)) from exc
            return reply, "neutral", self.provider.name
        if pending.local_action:
            reply, emotion, source = await self._apply_local(
                pending.local_action, pending.desktop_session, wait)
            try:
                for alias, desktop_id in pending.aliases.items():
                    await asyncio.to_thread(learn_alias, alias, desktop_id)
            except AppError as exc:
                # The application was already opened. Never report that as a failure.
                reply += f"\n\n{exc}"
            return reply, emotion, source
        with file_errors():
            reply = await asyncio.to_thread(pending.proposal.apply)
        return reply, "neutral", self.provider.name

    def clear(self, session_id: str) -> None:
        if session_id.startswith("saved-"):
            history.clear(session_id)
        self.sessions.pop(session_id, None)
