import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.providers import FakeProvider, _visible_reply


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

