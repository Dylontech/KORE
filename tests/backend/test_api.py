import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.config import Settings, load_settings
from kore.core import ConversationStore
from kore.providers import (
    ExternalProvider,
    FakeProvider,
    ProviderError,
    RoutedProvider,
    _visible_reply,
)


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


def test_reasoning_is_not_visible():
    assert _visible_reply("pensamiento\n</think>\nRespuesta final") == "Respuesta final"
    assert _visible_reply("<think>pensamiento</think>Respuesta final") == "Respuesta final"


@pytest.mark.asyncio
async def test_history_and_retry_cache_share_the_same_bound():
    store = ConversationStore(FakeProvider())
    for i in range(100):
        await store.chat("p", str(i), str(i))
    assert list(store.sessions["p"].results) == [str(i) for i in range(90, 100)]
    assert (await store.chat("p", "0", "otro"))[0] == "Prueba local: otro"
    async with store.sessions["p"].lock:
        for i in range(40):
            await store.chat(str(i), "r", "hola")
        assert len(store.sessions) == 32
        with pytest.raises(ProviderError, match="procesando"):
            await store.chat("p", "new", "hola")


@pytest.mark.asyncio
async def test_timeout_releases_turn_for_retry(monkeypatch, app):
    original = FakeProvider.complete

    async def timeout(*args):
        raise TimeoutError

    request = {"session_id": "p", "request_id": "r", "message": "hola"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        monkeypatch.setattr(FakeProvider, "complete", timeout)
        response = await client.post("/v1/chat", json=request)
        assert response.status_code == 504
        assert response.json()["error"]["retryable"]
        monkeypatch.setattr(FakeProvider, "complete", original)
        assert (await client.post("/v1/chat", json=request)).is_success


@pytest.mark.asyncio
async def test_switch_keeps_history_and_keys_private(tmp_path, monkeypatch):
    monkeypatch.setattr("kore.config._config_path", lambda: tmp_path / "config.toml")
    provider = RoutedProvider(FakeProvider(), None, Settings(provider="fake"))
    app = create_app(provider)
    seen = []

    async def complete(self, turns):
        seen.extend(turns)
        return "ok", "neutral"

    monkeypatch.setattr(ExternalProvider, "complete", complete)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        request = {"session_id": "p", "request_id": "r", "message": "local"}
        assert (await client.post("/v1/chat", json=request)).is_success
        settings = {"provider": "deepseek", "model": "deepseek-chat"}
        assert (await client.put("/v1/settings", json={**settings, "api_key": "dummy"})).is_success
        assert (await client.post("/v1/chat", json={**request, "message": "nuevo"})).is_success
        assert seen == [{"role": "user", "content": "nuevo"}]
        custom = {**settings, "endpoint": "https://example.invalid/v1"}
        assert not (await client.put("/v1/settings", json=custom)).json()["api_key_set"]
        assert provider.chat.api_key is None
        assert (await client.put("/v1/settings", json={**settings, "api_key": "  "})).json()["api_key_set"]
        assert provider.chat.api_key == "dummy"
        assert (await client.put("/v1/settings", json={"provider": "gemini", "model": "  "})).status_code == 422
        assert load_settings().api_keys["deepseek:deepseek-chat"] == "dummy"


@pytest.mark.asyncio
async def test_failed_save_keeps_previous_settings(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    monkeypatch.setattr("kore.config._config_path", lambda: path)
    provider = RoutedProvider(FakeProvider(), None, Settings(provider="fake"))
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://test") as client:
        assert (await client.put("/v1/settings", json={"provider": "gemini", "model": "first"})).is_success
        original = path.read_bytes()

        def fail_replace(*args):
            raise PermissionError

        monkeypatch.setattr(type(path), "replace", fail_replace)
        response = await client.put("/v1/settings", json={"provider": "deepseek", "model": "m", "api_key": "dummy"})
        assert response.json()["error"]["code"] == "save_failed"
        assert provider.name == "gemini"
        assert path.read_bytes() == original
        assert list(tmp_path.iterdir()) == [path]


@pytest.mark.asyncio
async def test_operational_request_uses_external_directly(monkeypatch):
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
        assert (await client.post("/v1/chat", json={**request, "external_approved": True})).status_code == 409
        response = await client.post("/v1/chat", json=request)
        assert response.json()["requires_approval"] is False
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
        assert response.json()["ok"] is True
        assert response.json()["api_key_set"] is True
        assert (await client.get("/v1/settings")).json() == response.json()
        assert "secret" not in response.text
        assert provider.name == "deepseek"
    assert config_file.stat().st_mode & 0o777 == 0o600


@pytest.mark.asyncio
async def test_api_keys_are_independent_per_provider_and_model(monkeypatch, tmp_path):
    config_file = tmp_path / "config.toml"
    monkeypatch.setattr("kore.config._config_path", lambda: config_file)
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(Settings(provider="fake", runtime_dir=tmp_path))
    app = create_app(provider)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = await client.put(
            "/v1/settings",
            json={"provider": "deepseek", "model": "deepseek-chat", "api_key": "deep-key"},
        )
        assert first.json()["api_key_set"] is True

        second = await client.put(
            "/v1/settings",
            json={"provider": "deepseek", "model": "deepseek-reasoner", "api_key": "reasoner-key"},
        )
        assert second.json()["api_key_set"] is True

        unrelated = await client.put(
            "/v1/settings",
            json={"provider": "gemini", "model": "gemini-2.5-flash"},
        )
        assert unrelated.json()["api_key_set"] is False

        back_to_first = await client.put(
            "/v1/settings",
            json={"provider": "deepseek", "model": "deepseek-chat"},
        )
        assert back_to_first.json()["api_key_set"] is True

        fake = await client.put(
            "/v1/settings",
            json={"provider": "fake", "model": "fake", "api_key": "must-not-be-used"},
        )
        assert fake.json()["api_key_set"] is False
        assert (await client.put("/v1/settings", json={"provider": "ollama", "model": "m"})).status_code == 422

    saved = config_file.read_text(encoding="utf-8")
    assert '"deepseek:deepseek-chat" = "deep-key"' in saved
    assert '"deepseek:deepseek-reasoner" = "reasoner-key"' in saved
    assert "must-not-be-used" not in saved


@pytest.mark.asyncio
async def test_models_endpoint_reads_openai_compatible_catalog(monkeypatch):
    class Response:
        status_code = 200

        def json(self):
            return {"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]}

    class Client:
        def __init__(self, *, timeout):
            assert timeout == 20

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, headers):
            assert url == "https://api.deepseek.com/v1/models"
            assert headers["authorization"] == "Bearer secret"
            return Response()

    monkeypatch.setattr("kore.providers.httpx.AsyncClient", Client)
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(
        Settings(
            provider="deepseek",
            external_model="deepseek-chat",
            api_keys={"deepseek:deepseek-chat": "secret"},
        )
    )
    app = create_app(provider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/models", json={"provider": "deepseek", "model": "deepseek-chat"}
        )
    assert response.json() == {"ok": True, "provider": "deepseek", "models": ["deepseek-chat", "deepseek-reasoner"]}


@pytest.mark.asyncio
async def test_models_endpoint_uses_default_provider_endpoint(monkeypatch):
    class Response:
        status_code = 200

        def json(self):
            return {"data": [{"id": "deepseek-flash"}]}

    class Client:
        def __init__(self, *, timeout):
            assert timeout == 20

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, headers):
            assert url == "https://api.deepseek.com/v1/models"
            assert headers["authorization"] == "Bearer secret"
            return Response()

    monkeypatch.setattr("kore.providers.httpx.AsyncClient", Client)
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(
        Settings(provider="gemini", api_keys={"deepseek:deepseek-flash": "secret"})
    )
    app = create_app(provider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/v1/models", json={"provider": "deepseek", "model": "deepseek-flash"}
        )
    assert response.json() == {"ok": True, "provider": "deepseek", "models": ["deepseek-flash"]}


@pytest.mark.parametrize("endpoint", [
    "http://api.invalid/v1", "https://user:private@example.invalid",
    "https://example.invalid/?key=private", "file:///tmp/model", "http://localhost.example.invalid",
])
async def test_remote_endpoints_reject_unsafe_urls_before_saving_or_sending(endpoint, tmp_path, monkeypatch):
    monkeypatch.setattr("kore.config._config_path", lambda: tmp_path / "config.toml")
    provider = RoutedProvider(FakeProvider(), None, Settings(provider="fake"))
    data = {"provider": "gemini", "model": "model", "endpoint": endpoint, "api_key": "private"}
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://test") as client:
        for response in (await client.put("/v1/settings", json=data), await client.post("/v1/models", json=data)):
            assert response.status_code == 422 and "private" not in response.text
    assert not list(tmp_path.iterdir())
    with pytest.raises(ProviderError, match="HTTPS"):
        await ExternalProvider(endpoint, "model", "private").complete([])


async def test_gemini_uses_header_for_completion_and_model_listing(monkeypatch):
    import httpx

    def respond(request):
        assert "private" not in str(request.url)
        assert request.headers["x-goog-api-key"] == "private"
        assert "authorization" not in request.headers
        if request.method == "GET":
            return httpx.Response(200, json={"models": [{"name": "models/test"}]})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: AsyncClient(
        transport=httpx.MockTransport(respond), **kwargs,
    ))
    provider = ExternalProvider("https://example.invalid", "test", "private", "gemini")
    assert await provider.list_models() == ["test"]
    assert await provider.complete([]) == ("ok", "neutral")
