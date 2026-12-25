import secrets
from dataclasses import replace

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import (
    SpeechSettings,
    api_key_for,
    credential_key,
    default_endpoint,
    load_speech_settings,
    save_settings,
    save_speech_settings,
)
from .contracts import (
    ChatRequest,
    ChatResponse,
    ChatsRequest,
    ClearRequest,
    ClearResponse,
    HealthResponse,
    ModelsRequest,
    ModelsResponse,
    SettingsResponse,
    SettingsUpdate,
    SpeechResponse,
    SpeechUpdate,
    VoiceCorrectionRequest,
    VoiceCorrectionResponse,
)
from .core import Approval, ConversationStore
from .providers import (
    VOICE_CORRECTION_PROMPT,
    ExternalProvider,
    ProviderError,
    RoutedProvider,
)
from .stt import DEEPSEEK_ASR_ENDPOINT, MAX_BYTES, SpeechAPI


def create_app(provider) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None)
    store = ConversationStore(provider)
    legacy_speech = SpeechSettings.from_environment()
    saved_speech = load_speech_settings()
    speech_revision = secrets.token_hex(12)

    def current_speech() -> SpeechSettings:
        if saved_speech is None:
            return legacy_speech
        if not saved_speech.api_key and legacy_speech.matches(saved_speech.endpoint, saved_speech.model):
            return replace(saved_speech, api_key=legacy_speech.api_key)
        return saved_speech

    def public_speech() -> SpeechResponse:
        speech = current_speech()
        return SpeechResponse(mode=speech.mode, model=speech.model, endpoint=speech.endpoint,
                              api_key_set=bool(speech.api_key))

    def correction_enabled() -> bool:
        settings = getattr(provider, "settings", None)
        return bool(settings and settings.voice_correction)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        if any(error["loc"] == ("body", "endpoint") for error in _exc.errors()):
            return JSONResponse(status_code=422, content={"ok": False, "request_id": None, "error": {
                "code": "invalid_request", "message": "Usa HTTPS o HTTP en localhost, sin credenciales ni parámetros en la dirección.", "retryable": False,
            }})
        return JSONResponse(status_code=422, content={"ok": False, "request_id": None, "error": {"code": "invalid_request", "message": "La entrada no es válida.", "retryable": False}})

    @app.get("/v1/health", response_model=HealthResponse, response_model_exclude_none=True)
    async def health():
        if provider.name == "ollama":
            settings = provider.settings
            if not settings.model:
                raise HTTPException(
                    status_code=503,
                    detail={"code": "model_missing", "message": "No hay un modelo de Ollama configurado.", "retryable": False},
                )
            try:
                await provider.local.list_models()
            except ProviderError as exc:
                status = {"timeout": 504, "provider_unavailable": 503, "invalid_response": 502}.get(exc.code, 503)
                raise HTTPException(
                    status_code=status,
                    detail={"code": exc.code, "message": exc.message, "retryable": exc.code in {"timeout", "provider_unavailable"}},
                ) from exc
        return HealthResponse(provider=provider.name,
                              voice_correction=correction_enabled() or None)

    @app.get("/v1/settings", response_model=SettingsResponse)
    async def get_settings():
        settings = provider.settings
        endpoint = settings.ollama_url if settings.provider == "ollama" else settings.external_url
        model = settings.model if settings.provider == "ollama" else settings.external_model
        advanced_key = credential_key(
            settings.advanced_provider, settings.advanced_model, settings.advanced_url
        )
        return SettingsResponse(
            speech=public_speech(),
            voice_correction=settings.voice_correction,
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
        local = request.provider in {"ollama", "fake"}
        if request.advanced_only:
            if local:
                raise HTTPException(422, {"code": "invalid_request", "message": "Selecciona una API externa.", "retryable": False})
            settings = replace(
                old, advanced_provider=request.provider, advanced_model=model,
                advanced_url=endpoint or default_endpoint(request.provider), api_keys=api_keys,
            )
        else:
            settings = replace(
                old,
                provider=request.provider,
                voice_correction=not local and (
                    request.voice_correction if request.voice_correction is not None
                    else old.voice_correction and key_name == credential_key(
                        old.provider, old.external_model or old.model, old.external_url
                    )
                ),
                model=model,
                ollama_url=(endpoint or old.ollama_url) if request.provider == "ollama" else old.ollama_url,
                external_url=old.external_url if local else (endpoint or default_endpoint(request.provider)),
                external_model=old.external_model if local else model,
                api_keys=api_keys,
            )
            # Keep the last API usable when switching back to local chat.
            if local and not old.advanced_provider and old.provider not in {"ollama", "fake"}:
                settings = replace(
                    settings, advanced_provider=old.provider,
                    advanced_url=old.external_url or default_endpoint(old.provider),
                    advanced_model=old.external_model or old.model,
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

    @app.post("/v1/models", response_model=ModelsResponse)
    async def list_models(request: ModelsRequest):
        current = provider.settings
        if request.provider == "ollama":
            endpoint = request.endpoint or current.ollama_url
            api_key = None
        else:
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
        nonlocal saved_speech, speech_revision
        endpoint, model = request.endpoint, request.model.strip()
        deepseek_asr = endpoint.rstrip("/") == DEEPSEEK_ASR_ENDPOINT
        if ((request.mode != "local" and not endpoint)
                or (endpoint and not model and not deepseek_asr)
                or (model and not endpoint)):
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
        settings = SpeechSettings(request.mode, endpoint, model, key)
        try:
            save_speech_settings(settings)
        except OSError as exc:
            raise HTTPException(500, {"code": "save_failed", "message": "No pude guardar la configuración de voz.", "retryable": True}) from exc
        if settings != saved_speech:
            saved_speech = settings
            speech_revision = secrets.token_hex(12)
        return {"ok": True, "speech": public_speech()}

    @app.get("/v1/stt")
    async def speech_settings():
        speech = current_speech()
        return {"enabled": SpeechAPI.configured(speech) is not None, "mode": speech.mode,
                "revision": speech_revision}

    @app.post("/v1/stt")
    async def transcribe(request: Request):
        speech = SpeechAPI.configured(current_speech())
        if speech is None:
            raise ProviderError("voice_disabled", "La transcripción remota está desactivada.")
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

    @app.post("/v1/voice-correct", response_model=VoiceCorrectionResponse)
    async def correct_voice(request: VoiceCorrectionRequest):
        text = request.text.strip()
        if not text:
            raise HTTPException(
                422,
                {"code": "invalid_request", "message": "La transcripción está vacía.", "retryable": False},
            )
        selected = provider.local if isinstance(provider, RoutedProvider) else provider
        if not isinstance(selected, ExternalProvider):
            raise ProviderError(
                "external_not_configured",
                "La corrección de voz requiere un proveedor externo de chat.",
            )
        if not correction_enabled():
            raise ProviderError("voice_disabled", "Activa la corrección remota de dictado en Ajustes.")
        corrected, _ = await selected.complete(
            [{"role": "user", "content": text}],
            prompt=VOICE_CORRECTION_PROMPT,
        )
        corrected = corrected.strip()
        if not corrected or len(corrected) > 2000:
            raise ProviderError(
                "invalid_response",
                "El proveedor devolvió una corrección vacía o demasiado larga.",
            )
        return VoiceCorrectionResponse(request_id=request.request_id, text=corrected)

    @app.post("/v1/chats")
    async def chats(request: ChatsRequest):
        return {"ok": True, "action": request.action, **store.manage_chats(request)}

    @app.post("/v1/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest):
        message = request.message.strip()
        if not message:
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "El mensaje no puede estar vacío.", "retryable": False})
        if request.external_approved:
            raise ProviderError("approval_invalid", "Actualiza el cliente: se requiere un permiso con token.")
        result = await store.chat(
            request.session_id, request.request_id, message, voice=request.source == "voice",
            approval_id=request.approval_id, decision=request.decision, resume_after=request.resume_after,
            desktop_session=request.desktop_session,
        )
        if isinstance(result, Approval):
            reason, scope = result.describe(provider)
            return ChatResponse(
                session_id=request.session_id, request_id=request.request_id,
                reply=reason, provider=provider.name, emotion="neutral",
                requires_approval=True, approval_reason=reason, approval_scope=scope,
                approval_kind=result.kind, approval_id=result.token,
            )
        reply, emotion, source = result
        return ChatResponse(session_id=request.session_id, request_id=request.request_id, reply=reply, provider=source, emotion=emotion)

    @app.post("/v1/clear", response_model=ClearResponse)
    async def clear(request: ClearRequest):
        store.clear(request.session_id)
        return ClearResponse(session_id=request.session_id)

    @app.exception_handler(ProviderError)
    async def provider_error(_request: Request, exc: ProviderError):
        status = {
            "voice_disabled": 403, "app_error": 409, "approval_invalid": 409, "file_error": 409, "busy": 409,
            "request_conflict": 409, "model_missing": 503, "provider_unavailable": 503,
            "timeout": 504, "invalid_response": 502, "external_not_configured": 503,
            "external_auth": 502, "chat_missing": 404, "invalid_request": 422,
        }.get(exc.code, 500)
        return JSONResponse(status_code=status, content={"ok": False, "request_id": None, "error": {
            "code": exc.code, "message": exc.message,
            "retryable": exc.code in {"busy", "provider_unavailable", "timeout"},
        }})

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "internal_error", "message": str(exc.detail), "retryable": False}
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "request_id": None, "error": detail})

    return app

