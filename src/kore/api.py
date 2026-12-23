from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import Settings, default_endpoint, save_settings
from .contracts import ChatRequest, ChatResponse, ClearRequest, ClearResponse, HealthResponse, SettingsResponse, SettingsUpdate
from .core import ConversationStore
from .providers import ExternalApprovalRequired, ProviderError


def create_app(provider) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None)
    store = ConversationStore(provider)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"ok": False, "request_id": None, "error": {"code": "invalid_request", "message": "La entrada no es válida.", "retryable": False}})

    @app.get("/v1/health", response_model=HealthResponse)
    async def health():
        return HealthResponse(provider=provider.name)

    @app.get("/v1/settings", response_model=SettingsResponse)
    async def get_settings():
        settings = provider.settings
        endpoint = settings.ollama_url if settings.provider == "ollama" else settings.external_url
        model = settings.model if settings.provider == "ollama" else settings.external_model
        return SettingsResponse(
            provider=settings.provider,
            model=model,
            endpoint=endpoint,
            api_key_set=bool(settings.external_api_key),
        )

    @app.put("/v1/settings", response_model=SettingsResponse)
    async def update_settings(request: SettingsUpdate):
        old = provider.settings
        settings = Settings(
            provider=request.provider,
            model=request.model if request.provider == "ollama" else old.model,
            ollama_url=request.endpoint if request.provider == "ollama" and request.endpoint else old.ollama_url,
            external_url=request.endpoint if request.provider != "ollama" else old.external_url,
            external_model=request.model if request.provider != "ollama" else old.external_model,
            external_api_key=request.api_key if request.api_key is not None else old.external_api_key,
            runtime_dir=old.runtime_dir,
        )
        if settings.provider != "ollama" and not settings.external_url:
            settings = Settings(
                provider=settings.provider,
                model=settings.model,
                ollama_url=settings.ollama_url,
                external_url=default_endpoint(settings.provider),
                external_model=settings.external_model,
                external_api_key=settings.external_api_key,
                runtime_dir=settings.runtime_dir,
            )
        save_settings(settings)
        provider.configure(settings)
        endpoint = settings.ollama_url if settings.provider == "ollama" else settings.external_url
        model = settings.model if settings.provider == "ollama" else settings.external_model
        return SettingsResponse(provider=settings.provider, model=model, endpoint=endpoint, api_key_set=bool(settings.external_api_key))

    @app.post("/v1/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest):
        message = request.message.strip()
        if not message:
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "El mensaje no puede estar vacío.", "retryable": False})
        try:
            reply, emotion, source = await store.chat(
                request.session_id, request.request_id, message, request.external_approved
            )
        except ExternalApprovalRequired as exc:
            return ChatResponse(
                session_id=request.session_id,
                request_id=request.request_id,
                reply=exc.reason,
                provider=provider.name,
                emotion="neutral",
                requires_approval=True,
                approval_reason=exc.reason,
                approval_scope=exc.scope,
            )
        except ProviderError as exc:
            status = {"busy": 409, "request_conflict": 409, "model_missing": 503, "provider_unavailable": 503, "timeout": 504, "invalid_response": 502, "external_not_configured": 503, "external_auth": 502}.get(exc.code, 500)
            raise HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message, "retryable": exc.code in {"busy", "provider_unavailable"}}) from exc
        return ChatResponse(session_id=request.session_id, request_id=request.request_id, reply=reply, provider=source, emotion=emotion)

    @app.post("/v1/clear", response_model=ClearResponse)
    async def clear(request: ClearRequest):
        store.clear(request.session_id)
        return ClearResponse(session_id=request.session_id)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "internal_error", "message": str(exc.detail), "retryable": False}
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "request_id": None, "error": detail})

    return app

