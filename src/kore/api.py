from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .contracts import ChatRequest, ChatResponse, ClearRequest, ClearResponse, HealthResponse
from .core import ConversationStore
from .providers import ProviderError


def create_app(provider) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None)
    store = ConversationStore(provider)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"ok": False, "request_id": None, "error": {"code": "invalid_request", "message": "La entrada no es válida.", "retryable": False}})

    @app.get("/v1/health", response_model=HealthResponse)
    async def health():
        return HealthResponse(provider=provider.name)

    @app.post("/v1/chat", response_model=ChatResponse)
    async def chat(request: ChatRequest):
        message = request.message.strip()
        if not message:
            raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": "El mensaje no puede estar vacío.", "retryable": False})
        try:
            reply, emotion = await store.chat(request.session_id, request.request_id, message)
        except ProviderError as exc:
            status = {"busy": 409, "request_conflict": 409, "model_missing": 503, "provider_unavailable": 503, "timeout": 504, "invalid_response": 502}.get(exc.code, 500)
            raise HTTPException(status_code=status, detail={"code": exc.code, "message": exc.message, "retryable": exc.code in {"busy", "provider_unavailable"}}) from exc
        return ChatResponse(session_id=request.session_id, request_id=request.request_id, reply=reply, provider=provider.name, emotion=emotion)

    @app.post("/v1/clear", response_model=ClearResponse)
    async def clear(request: ClearRequest):
        store.clear(request.session_id)
        return ClearResponse(session_id=request.session_id)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "internal_error", "message": str(exc.detail), "retryable": False}
        return JSONResponse(status_code=exc.status_code, content={"ok": False, "request_id": None, "error": detail})

    return app

