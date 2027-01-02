import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from dataclasses import asdict, replace

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse

from . import deadlines, delegate, games, mail, memory, modes, personality, room, screen, whatsapp
from .catalog import AppError
from .config import (
    SpeechOutput,
    SpeechSettings,
    Suggestions,
    ToolSources,
    api_key_for,
    credential_key,
    default_endpoint,
    load_memory_sharing,
    load_permissions,
    load_speech_output,
    load_speech_settings,
    load_tool_sources,
    save_memory_sharing,
    save_permissions,
    save_settings,
    save_speech_output,
    save_speech_settings,
    save_tool_sources,
)
from .contracts import (
    ChatRequest,
    ChatResponse,
    ChatsRequest,
    ClearRequest,
    ClearResponse,
    HealthResponse,
    InitiativeSettings,
    MailResponse,
    MailUpdate,
    MemoriesRequest,
    ModelsRequest,
    ModelsResponse,
    ModesRequest,
    PermissionsUpdate,
    PersonalitySettings,
    ProblemsRequest,
    RoomRequest,
    ScreenRequest,
    SettingsResponse,
    SettingsUpdate,
    SpeechOutputSettings,
    SpeechResponse,
    SpeechUpdate,
    StopRequest,
    TasksRequest,
    ToolSettings,
    WhatsAppChat,
    WhatsAppMedia,
    WhatsAppResponse,
    WhatsAppUpdate,
)
from .core import Approval, ConversationStore
from .providers import ProviderError
from .stt import DEEPSEEK_ASR_ENDPOINT, MAX_BYTES, SpeechAPI


def error_body(code: str, message: str) -> dict:
    return {"ok": False, "request_id": None, "error": {
        "code": code, "message": message, "retryable": code in {"busy", "provider_unavailable", "timeout"},
    }}


def create_app(provider) -> FastAPI:
    store = ConversationStore(provider, sudo_only=load_permissions())

    @asynccontextmanager
    async def lifespan(_app):
        # Without return_exceptions, the first task to stop would cut short the cleanup of the others.
        background = asyncio.gather(store.assistant.scheduler.run(), store.assistant.watcher.run(),
                                    store.assistant.initiative.run(), store.assistant.whatsapp.run(),
                                    store.assistant.agents.run(),
                                    return_exceptions=True)
        try:
            yield
        finally:
            background.cancel()
            await asyncio.gather(background, return_exceptions=True)

    app = FastAPI(docs_url=None, redoc_url=None, lifespan=lifespan)
    legacy_speech = SpeechSettings.from_environment()
    saved_speech = load_speech_settings()
    speech_output = load_speech_output()
    speech_revision = secrets.token_hex(12)

    def current_speech() -> SpeechSettings:
        if saved_speech is None:
            return legacy_speech
        if not saved_speech.api_key and legacy_speech.matches(saved_speech.endpoint, saved_speech.model):
            return replace(saved_speech, api_key=legacy_speech.api_key)
        return saved_speech

    def public_speech() -> SpeechResponse:
        speech = current_speech()
        return SpeechResponse(model=speech.model, endpoint=speech.endpoint,
                              api_key_set=bool(speech.api_key),
                              output=SpeechOutputSettings(**asdict(speech_output)))

    def volume(request: ChatRequest, private: bool) -> float | None:
        if request.source != "voice" or not speech_output.enabled or (private and not speech_output.read_private):
            return None
        return speech_output.volume

    def spoken_volume(request: ChatRequest) -> float | None:
        if store.silent(request.session_id, request.request_id):
            return None
        return volume(request, store.private(request.session_id, request.request_id))

    async def public_mail() -> MailResponse:
        try:
            saved = await asyncio.to_thread(mail.account)
        except ProviderError:
            saved = None  # The other settings must stay reachable.
        if not saved:
            return MailResponse()
        return MailResponse(address=saved["address"], notify=bool(saved["notify"]),
                            rejected=store.assistant.watcher.rejected)

    async def public_whatsapp() -> WhatsAppResponse:
        bridge = store.assistant.whatsapp
        try:
            saved = await asyncio.to_thread(whatsapp.account)
        except ProviderError:
            saved = None  # The other settings must stay reachable.
        return WhatsAppResponse(
            state=bridge.state, detail=whatsapp.DETAILS.get(bridge.state, ""), linked=bool(saved), qr=bridge.qr,
            name=saved["name"] if saved else "", notify=bool(saved["notify"]) if saved else True,
            voice=bool(saved and saved["voice"]), voice_error=store.assistant.voice.failure)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        if any(error["loc"] == ("body", "endpoint") for error in _exc.errors()):
            return JSONResponse(status_code=422, content={"ok": False, "request_id": None, "error": {
                "code": "invalid_request", "message": "Usa HTTPS o HTTP en localhost, sin credenciales ni parámetros en la dirección.", "retryable": False,
            }})
        return JSONResponse(status_code=422, content={"ok": False, "request_id": None, "error": {"code": "invalid_request", "message": "La entrada no es válida.", "retryable": False}})

    @app.get("/v1/health", response_model=HealthResponse)
    async def health():
        return HealthResponse(provider=provider.name)

    @app.get("/v1/settings", response_model=SettingsResponse)
    async def get_settings():
        settings = provider.settings
        endpoint, model = settings.external_url, settings.external_model
        advanced_key = credential_key(
            settings.advanced_provider, settings.advanced_model, settings.advanced_url
        )
        return SettingsResponse(
            speech=public_speech(),
            sudo_only=store.sudo_only,
            tools=ToolSettings(**asdict(load_tool_sources())),
            mail=await public_mail(),
            whatsapp=await public_whatsapp(),
            initiative=InitiativeSettings(**asdict(store.assistant.initiative.settings)),
            personality=PersonalitySettings(**asdict(personality.load())),
            advanced_provider=settings.advanced_provider,
            advanced_model=settings.advanced_model,
            advanced_endpoint=settings.advanced_url,
            advanced_key_set=bool(settings.api_keys.get(advanced_key)),
            provider=settings.provider,
            model=model,
            endpoint=endpoint,
            api_key_set=bool(api_key_for(settings, settings.provider, model)),
        )

    @app.put("/v1/settings", response_model=SettingsResponse)
    async def update_settings(request: SettingsUpdate):
        old = provider.settings
        model = (request.model or "").strip()
        if not model and request.provider != "fake":
            raise HTTPException(422, {"code": "model_missing", "message": "Selecciona un modelo.", "retryable": False})
        api_keys = dict(old.api_keys)
        endpoint = (request.endpoint or "").strip().rstrip("/")
        key_name = credential_key(request.provider, model, endpoint)
        api_key = (request.api_key or "").strip()
        if api_key and key_name:
            api_keys[key_name] = api_key
        fake = request.provider == "fake"
        if request.advanced_only:
            if fake:
                raise HTTPException(422, {"code": "invalid_request", "message": "Selecciona una API externa.", "retryable": False})
            settings = replace(
                old, advanced_provider=request.provider, advanced_model=model,
                advanced_url=endpoint or default_endpoint(request.provider), api_keys=api_keys,
            )
        else:
            settings = replace(
                old,
                provider=request.provider,
                model=model,
                external_url=old.external_url if fake else (endpoint or default_endpoint(request.provider)),
                external_model=old.external_model if fake else model,
                api_keys=api_keys,
            )
        try:
            save_settings(settings)
        except OSError as exc:
            raise HTTPException(500, {"code": "save_failed", "message": "No se pudo guardar la configuración. Revisa los permisos y el espacio disponible.", "retryable": True}) from exc
        if settings != old:
            # Never forward prior turns to a newly selected destination.
            store.sessions.clear()
            provider.configure(settings)
        return await get_settings()

    @app.put("/v1/permissions", response_model=SettingsResponse)
    async def update_permissions(request: PermissionsUpdate):
        try:
            if request.tools:
                save_tool_sources(ToolSources(**request.tools.model_dump()))
            save_permissions(request.sudo_only)
        except OSError as exc:
            raise HTTPException(500, {"code": "save_failed", "message": "No pude guardar los permisos.", "retryable": True}) from exc
        store.sudo_only = request.sudo_only
        return await get_settings()

    @app.post("/v1/screen")
    async def screen_programs(request: ScreenRequest):
        if request.action == "revoke":
            try:
                await asyncio.to_thread(screen.revoke, request.program)
            except AppError as exc:
                raise ProviderError("app_error", str(exc)) from exc
        return {"ok": True, "programs": [{"id": key, "label": label}
                                         for key, label in (await asyncio.to_thread(screen.allowed)).items()]}

    @app.put("/v1/initiative", response_model=SettingsResponse)
    async def update_initiative(request: InitiativeSettings):
        try:
            store.assistant.initiative.configure(Suggestions(**request.model_dump()))
        except OSError as exc:
            raise HTTPException(500, {"code": "save_failed", "message": "No pude guardar las sugerencias.", "retryable": True}) from exc
        return await get_settings()

    @app.put("/v1/personality", response_model=SettingsResponse)
    async def update_personality(request: PersonalitySettings):
        name = personality.valid_name(request.name)
        if name is None:
            raise ProviderError("invalid_request", f"El nombre admite hasta {personality.MAX_NAME} letras, sin números.")
        try:
            personality.save(personality.Personality(**request.model_dump() | {"name": name}))
        except OSError as exc:
            raise HTTPException(500, {"code": "save_failed", "message": "No pude guardar la personalidad.", "retryable": True}) from exc
        return await get_settings()

    @app.put("/v1/mail")
    async def update_mail(request: MailUpdate):
        if request.disconnect:
            await asyncio.to_thread(mail.disconnect)
            await asyncio.to_thread(deadlines.forget)
        else:
            await asyncio.to_thread(mail.connect, request.address, request.password, request.notify)
        if request.disconnect or request.password.strip():
            for session in store.sessions.values():  # Numbers of another mailbox.
                session.memo.clear()
        store.assistant.watcher.changed()
        store.assistant.initiative.changed.set()
        return {"ok": True, "mail": await public_mail()}

    @app.get("/v1/whatsapp")
    async def whatsapp_status():
        return {"ok": True, "whatsapp": await public_whatsapp()}

    @app.put("/v1/whatsapp")
    async def update_whatsapp(request: WhatsAppUpdate):
        bridge, warning = store.assistant.whatsapp, ""
        if request.action == "link":
            bridge.link()
        elif request.action == "notify":
            await asyncio.to_thread(whatsapp.set_notify, request.notify, request.voice)
            if not request.notify or request.voice is False:
                store.assistant.voice.stop()
            if not request.notify:
                store.assistant.notices.clear()
        elif request.action == "hush":
            store.assistant.voice.stop()
        else:
            if not await bridge.unlink():
                warning = ("Borré los datos de este equipo, pero WhatsApp no confirmó el cierre. "
                           "Quita «Kore» en tu teléfono, en Dispositivos vinculados.")
        return {"ok": True, "whatsapp": await public_whatsapp(), "warning": warning}

    @app.post("/v1/whatsapp/chat")
    async def whatsapp_chat(request: WhatsAppChat):
        windows = store.assistant.windows
        if request.close:
            windows.close(request.token)
            return {"ok": True}
        sent, reason = await windows.send(request.token, request.text) if request.text is not None else (None, "")
        return {"ok": True, "sent": sent, "reason": reason, "chat": await windows.view(request.token)}

    @app.post("/v1/whatsapp/media")
    async def whatsapp_media(request: WhatsAppMedia):
        return {"ok": True, "message": request.message,
                "media": await store.assistant.windows.media(request.token, request.message)}

    @app.post("/v1/models", response_model=ModelsResponse)
    async def list_models(request: ModelsRequest):
        current = provider.settings
        saved_url = current.external_url if request.provider == current.provider else None
        if request.provider == current.advanced_provider and request.model == current.advanced_model:
            saved_url = current.advanced_url
        expected = saved_url or default_endpoint(request.provider)
        endpoint = request.endpoint or expected
        api_key = (request.api_key or "").strip()
        if not api_key and endpoint and endpoint.rstrip("/") == (expected or "").rstrip("/"):
            api_key = current.api_keys.get(credential_key(request.provider, request.model, endpoint))
        try:
            models = await provider.list_models(request.provider, endpoint, api_key)
        except ProviderError as exc:
            status = {"timeout": 504, "external_auth": 502, "provider_unavailable": 503, "invalid_response": 502}.get(exc.code, 500)
            raise HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message, "retryable": exc.code in {"timeout", "provider_unavailable"}}) from exc
        return ModelsResponse(provider=request.provider, models=models)

    @app.put("/v1/stt")
    async def update_speech(request: SpeechUpdate):
        nonlocal saved_speech, speech_revision, speech_output
        endpoint, model = request.endpoint, request.model.strip()
        deepseek_asr = endpoint.rstrip("/") == DEEPSEEK_ASR_ENDPOINT
        # Both empty turns dictation off.
        if (endpoint and not model and not deepseek_asr) or (model and not endpoint):
            raise ProviderError("invalid_request", "Indica la URL y el modelo si el servicio lo requiere.")
        if deepseek_asr:
            model = ""
        key = request.api_key.strip()
        if key and (not endpoint or not key.isascii() or not key.isprintable()):
            raise ProviderError("invalid_request", "Revisa la clave de la API de voz y su dirección.")
        # Retain only a saved credential for this exact target. Environment keys
        # stay in memory; neither chat nor advanced API credentials are reused.
        if not key and saved_speech and saved_speech.matches(endpoint, model):
            key = saved_speech.api_key
        settings = SpeechSettings(endpoint, model, key)
        try:
            save_speech_settings(settings)
            if request.output:
                output = SpeechOutput(**request.output.model_dump())
                save_speech_output(output)
                speech_output = output
        except OSError as exc:
            raise HTTPException(500, {"code": "save_failed", "message": "No pude guardar la configuración de voz.", "retryable": True}) from exc
        if settings != saved_speech:
            saved_speech = settings
            speech_revision = secrets.token_hex(12)
        return {"ok": True, "speech": public_speech()}

    @app.get("/v1/stt")
    async def speech_settings():
        speech = current_speech()
        return {"enabled": SpeechAPI.configured(speech) is not None, "revision": speech_revision}

    @app.post("/v1/stt")
    async def transcribe(request: Request):
        speech = SpeechAPI.configured(current_speech())
        if speech is None:
            raise ProviderError("voice_disabled", "Configura la API de voz en ⚙ → Voz y audio.")
        revision = request.headers.get("x-kore-stt-revision", speech_revision)
        if request.headers.get("content-type") != "application/octet-stream":
            raise ProviderError("invalid_request", "Se requiere audio PCM de dictado.")
        pcm = bytearray()
        async for chunk in request.stream():
            if len(pcm) + len(chunk) > MAX_BYTES:
                raise ProviderError("invalid_request", "El dictado supera los 15 segundos.")
            pcm.extend(chunk)
        if revision != speech_revision:
            raise ProviderError("voice_disabled", "Cambió la API de voz. Repite el dictado.")
        return {"ok": True, "text": await speech.transcribe(bytes(pcm))}

    @app.post("/v1/chats")
    async def chats(request: ChatsRequest):
        return {"ok": True, "action": request.action, **store.manage_chats(request)}

    @app.post("/v1/memories")
    def memories(request: MemoriesRequest):  # In a thread: it reads and writes files.
        action = request.action
        if (action in {"edit", "delete"} and request.id is None) or (action == "share" and request.share is None) \
                or (action == "delete_project" and not (request.project or "").strip()):
            raise ProviderError("invalid_request", "Falta indicar el recuerdo.")
        if action == "add":
            memory.add(request.text, (request.project or "").strip() or None, "panel")
        elif action == "edit":
            memory.edit(request.id, request.text, request.project)
        elif action == "delete":
            memory.delete(request.id)
        elif action in {"delete_project", "delete_all"}:
            memory.delete_many(request.project if action == "delete_project" else None)
        elif action == "share":
            try:
                save_memory_sharing(request.share)
            except OSError as exc:
                raise ProviderError("save_failed", "No pude guardar ese ajuste.") from exc
        return {"ok": True, "action": action, "share": load_memory_sharing(),
                "memories": [item.public() for item in memory.items()]}

    @app.post("/v1/problems")
    async def problems(request: ProblemsRequest):
        """From VS Code. It only stores a task: Claude Code starts when the user allows it in Kore."""
        try:
            task = await asyncio.to_thread(delegate.from_problems, request.project, request.problems)
            number = await asyncio.to_thread(task.save)
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc
        count = len(request.problems)
        what = f"{count} {'problema' if count == 1 else 'problemas'} de {task.path.name}"
        await store.assistant.scheduler.announce(f"Tarea {number} para Claude Code",
                                                 f"{what}. Revísala y empiézala en + → Ver tareas de Claude.")
        return {"ok": True, "id": number,
                "message": f"Kore guardó la tarea {number} con {what}. Empiézala en + → Ver tareas de Claude."}

    @app.post("/v1/tasks")
    async def tasks(request: TasksRequest):
        action, number, result = request.action, request.id, {}
        if action != "list" and number is None:
            raise ProviderError("invalid_request", "Falta indicar la tarea.")
        try:
            if action == "review":
                result["review"] = (await asyncio.to_thread(delegate.review_of, number)).public()
            elif action == "accept":
                result["message"] = await asyncio.to_thread(delegate.accept, number, request.digest)
            elif action == "stop":
                result["message"] = await store.assistant.agents.stop(number)
            elif action == "test":
                result["message"] = await store.assistant.agents.tests.start(number, request.command.strip())
            elif action == "stop_test":
                result["message"] = await store.assistant.agents.tests.stop(number)
            elif action == "remove":
                result["message"] = await asyncio.to_thread(delegate.RemoveTask(number).apply)
            return {"ok": True, "action": action, "id": number, **result, "tasks": await asyncio.to_thread(delegate.public)}
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc

    @app.post("/v1/modes")
    async def kore_modes(request: ModesRequest):
        result = {}
        try:
            if request.action == "save":
                result["message"] = await asyncio.to_thread(
                    modes.save, request.name, [row.model_dump() for row in request.steps], request.replaces)
            elif request.action == "remove":
                result["message"] = await asyncio.to_thread(modes.remove, request.name)
            return {"ok": True, "action": request.action, **result, **await asyncio.to_thread(modes.public)}
        except AppError as exc:
            raise ProviderError("app_error", str(exc)) from exc

    @app.post("/v1/room")
    async def kore_room(request: RoomRequest):
        initiative = store.assistant.initiative
        if request.resting is not None:
            initiative.set_resting(request.resting)
        if request.play is not None:
            try:
                await asyncio.to_thread(games.play, request.play)
            except AppError as exc:
                raise ProviderError("app_error", str(exc)) from exc
        return {"ok": True, "resting": initiative.resting(), **await asyncio.to_thread(room.state)}

    working = set()  # A request goes on without its client: an approved action is never cut short.

    @app.post("/v1/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest):
        message = request.message.strip()
        if not message:
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "El mensaje no puede estar vacío.", "retryable": False})
        if request.external_approved:
            raise ProviderError("approval_invalid", "Actualiza el cliente: se requiere un permiso con token.")
        if not request.stream:
            return await respond(request, message)
        lines = asyncio.Queue()

        def on_event(event: dict) -> None:
            private = event.pop("private")
            if event["event"] == "text":
                event["speak_volume"] = volume(request, private)
            lines.put_nowait((False, json.dumps(event, ensure_ascii=False)))

        async def work():
            last = error_body("internal_error", "Kore tuvo un error interno. Revisa el registro del servicio.")
            try:
                last = (await respond(request, message, on_event)).model_dump(mode="json")
            except ProviderError as exc:
                last = error_body(exc.code, exc.message)
            finally:
                lines.put_nowait((True, json.dumps(last, ensure_ascii=False)))

        async def follow():
            done = False
            while not done:
                done, line = await lines.get()
                yield line + "\n"

        task = asyncio.create_task(work())
        working.add(task)
        task.add_done_callback(working.discard)
        return StreamingResponse(follow(), media_type="application/x-ndjson")

    async def respond(request: ChatRequest, message: str, on_event=None) -> ChatResponse:
        result = await store.chat(
            request.session_id, request.request_id, message, voice=request.source == "voice",
            approval_id=request.approval_id, decision=request.decision, resume_after=request.resume_after,
            desktop_session=request.desktop_session,
            question_id=request.question_id, answer=request.answer, on_event=on_event,
        )
        if isinstance(result, Approval):
            reason, scope = result.describe()
            view = result.local_action if result.kind == "view" else None
            return ChatResponse(
                session_id=request.session_id, request_id=request.request_id,
                reply=reason, provider=provider.name, emotion="neutral",
                requires_approval=True, approval_reason=reason, approval_scope=scope,
                approval_kind=result.kind, approval_id=result.token,
                approval_image=view.url if view else None, approval_lasting=bool(view and view.lasting),
            )
        reply, emotion, source = result
        return ChatResponse(session_id=request.session_id, request_id=request.request_id, reply=reply, provider=source, emotion=emotion,
                            question=store.question(request.session_id, request.request_id),
                            memories=store.memories(request.session_id, request.request_id),
                            consulted=store.consulted(request.session_id, request.request_id),
                            speak_volume=spoken_volume(request))

    @app.post("/v1/stop")
    async def stop(request: StopRequest):
        return {"ok": True, "stopped": store.stop(request.session_id, request.request_id)}

    @app.post("/v1/clear", response_model=ClearResponse)
    async def clear(request: ClearRequest):
        store.clear(request.session_id)
        return ClearResponse(session_id=request.session_id)

    @app.exception_handler(ProviderError)
    async def provider_error(_request: Request, exc: ProviderError):
        status = {
            "voice_disabled": 403, "app_error": 409, "approval_invalid": 409, "file_error": 409, "busy": 409,
            "reminder_error": 409, "mail_error": 409, "initiative_error": 409, "whatsapp_error": 409, "memory_error": 409,
            "request_conflict": 409, "cancelled": 409, "model_missing": 503, "provider_unavailable": 503,
            "timeout": 504, "invalid_response": 502, "external_not_configured": 503,
            "external_auth": 502, "chat_missing": 404, "invalid_request": 422,
        }.get(exc.code, 500)
        return JSONResponse(status_code=status, content=error_body(exc.code, exc.message))

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "internal_error", "message": str(exc.detail), "retryable": False}
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "request_id": None, "error": detail})

    return app

