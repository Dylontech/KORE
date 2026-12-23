import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.config import Settings
from kore.providers import ExternalProvider, FakeProvider, OllamaProvider, RoutedProvider, _visible_reply


@pytest.fixture
def app():
    return create_app(FakeProvider())


@pytest.mark.asyncio
async def test_contract_flow_and_idempotency(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/v1/health")).json() == {"ok": True, "api_version": 1, "provider": "fake"}
        request = {"session_id": "panel-1", "request_id": "turn-1", "message": "Hola, Kore"}
        response = await client.post("/v1/chat", json=request)
        assert response.status_code == 200
        assert response.json()["reply"] == "¡Hola! ¿En qué trabajamos hoy?"
        assert (await client.post("/v1/chat", json=request)).json() == response.json()
        conflict = {**request, "message": "otro"}
        assert (await client.post("/v1/chat", json=conflict)).status_code == 409
        assert (await client.post("/v1/clear", json={"session_id": "panel-1"})).json()["cleared"] is True


@pytest.mark.asyncio
async def test_invalid_input_and_literal_text(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/v1/chat", json={"session_id": "p", "request_id": "r", "message": "<b>hola</b>"})
        assert response.status_code == 200
        assert response.json()["reply"] == "Prueba local: <b>hola</b>"
        extra = {"session_id": "p", "request_id": "r2", "message": "ok", "extra": True}
        assert (await client.post("/v1/chat", json=extra)).status_code == 422


def test_ollama_reasoning_is_not_visible():
    assert _visible_reply("pensamiento\n</think>\nRespuesta final") == "Respuesta final"
    assert _visible_reply("<think>pensamiento</think>Respuesta final") == "Respuesta final"


@pytest.mark.asyncio
async def test_ollama_completion_limits_context_and_generation(monkeypatch):
    requests = []

    class Response:
        status_code = 200

        def json(self):
            return {"message": {"content": "respuesta local"}}

    class Client:
        def __init__(self, *, timeout):
            assert timeout == 60

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, *, json):
            requests.append((url, json))
            return Response()

    monkeypatch.setattr("kore.providers.httpx.AsyncClient", Client)
    reply, emotion = await OllamaProvider("http://localhost:11434/", "qwen3:4b").complete(
        [{"role": "user", "content": "hola"}]
    )

    assert (reply, emotion) == ("respuesta local", "neutral")
    assert requests[0][0] == "http://localhost:11434/api/chat"
    assert requests[0][1]["options"] == {"num_ctx": 8192, "num_predict": 2048}


@pytest.mark.asyncio
async def test_operational_request_requires_approval_then_uses_external(monkeypatch):
    class Response:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "Plan externo"}}]}

    class Client:
        def __init__(self, *, timeout):
            assert timeout == 120

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, *, headers, json):
            assert url == "https://api.example/v1/chat/completions"
            assert headers["authorization"] == "Bearer secret"
            assert json["stream"] is False
            return Response()

    monkeypatch.setattr("kore.providers.httpx.AsyncClient", Client)
    provider = RoutedProvider(FakeProvider(), ExternalProvider("https://api.example/v1", "large", "secret"))
    from kore.api import create_app

    app = create_app(provider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        request = {"session_id": "p", "request_id": "r1", "message": "crea un archivo de configuración"}
        approval = await client.post("/v1/chat", json=request)
        assert approval.status_code == 200
        assert approval.json()["requires_approval"] is True
        assert "API externa" in approval.json()["approval_scope"]

        approved = {**request, "request_id": "r2", "external_approved": True}
        response = await client.post("/v1/chat", json=approved)
        assert response.json()["reply"] == "Plan externo"
        assert response.json()["provider"] == "external"


@pytest.mark.asyncio
async def test_settings_endpoint_reconfigures_and_persists(monkeypatch, tmp_path):
    config_file = tmp_path / "config.toml"
    monkeypatch.setattr("kore.config._config_path", lambda: config_file)
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(Settings(provider="fake", runtime_dir=tmp_path))
    app = create_app(provider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/v1/settings")).json()["provider"] == "fake"
        response = await client.put(
            "/v1/settings",
            json={"provider": "deepseek", "model": "deepseek-chat", "endpoint": "", "api_key": "secret"},
        )
        assert response.json()["provider"] == "deepseek"
        assert response.json()["api_key_set"] is True
        assert provider.name == "deepseek"
    assert config_file.stat().st_mode & 0o777 == 0o600

