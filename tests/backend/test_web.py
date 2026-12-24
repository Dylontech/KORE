import json

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.providers import ExternalProvider, FakeProvider, ProviderError, RoutedProvider
from kore.web import search_query, web_search


QUERY = "Arch Linux"
URL = "https://archlinux.org/"
SOURCE = {"url": URL, "title": "Sitio oficial"}
API = ExternalProvider("https://search.invalid/v1", "deepseek-flash", "test-key", "deepseek")


def deepseek_result():
    citation = {"type": "url_citation", "url_citation": {**SOURCE, "end_index": len(QUERY)}}
    return {"choices": [{"message": {
        "content": QUERY + " es una distribución.",
        "annotations": [citation, citation, {"type": "url_citation", "url_citation": {
            "url": "javascript:alert(1)", "title": "insegura",
        }}],
        "server_tool_calls": [{"calls": [{
            "type": "deepseek_web_search", "status": "completed", "sources": [SOURCE],
        }]}],
    }}]}


@pytest.fixture
def remote(monkeypatch):
    requests = []
    result = {"status": 200, "data": deepseek_result()}

    def respond(request):
        requests.append(request)
        if result["status"] == "timeout":
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(result["status"], json=result["data"])

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: AsyncClient(
        transport=httpx.MockTransport(respond), **kwargs,
    ))
    return requests, result


@pytest.mark.parametrize(("message", "expected"), [
    ("/web Arch Linux", QUERY), ("/buscar: Arch Linux", QUERY),
    ("Kore, ¿puedes buscar en internet Arch Linux?", QUERY),
    ("quiero que busques en internet Arch Linux", QUERY),
    ("haz una búsqueda web: Arch Linux", QUERY),
    ("Busca en la web: Arch Linux", QUERY), ("Búscame Arch Linux", QUERY),
    ("¿Podrías hacer una búsqueda en Google Arch Linux?", QUERY),
    ("investiga en línea Arch Linux", QUERY), ("busca en mi equipo Arch Linux", None),
    ("busca archivos en Documentos", None), ("busca ~/notas", None),
    ("abre Steam", None), ("No busques en internet", None), ("¿Qué es internet?", None),
    ("consulta el historial", None), ("crea un sitio web", None),
])
def test_search_intent(message, expected):
    assert search_query(message) == expected


async def test_single_approval_query_only_no_actions_or_history(remote, monkeypatch):
    requests, _ = remote
    provider = RoutedProvider(FakeProvider(), API)
    monkeypatch.setattr("kore.core.parse_action", lambda *_: pytest.fail("No se ejecutan resultados web"))
    request = {"session_id": "panel", "request_id": "r", "message": "/web " + QUERY}
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore") as client:
        async def post(**changes):
            return await client.post("/v1/chat", json={**request, **changes})

        assert (await post(request_id="before", message="privado")).is_success
        review = (await post()).json()
        assert review["requires_approval"] and review["approval_kind"] == "search"
        assert "temporalmente de fake a deepseek · deepseek-flash" in review["approval_reason"]
        assert API.url in review["approval_scope"] and review["approval_scope"].endswith(QUERY)
        assert "privado" not in str(review) and API.api_key not in str(review)
        assert (await post()).json() == review
        approval = {"approval_id": review["approval_id"], "decision": "search"}
        for change in ({"approval_id": "otro"}, {"session_id": "otra"}, {"request_id": "otro"},
                       {"message": "/web otra"}, {"decision": "send"}, {"decision": "apply"}):
            assert (await post(**{**approval, **change})).status_code == 409
        assert (await post(external_approved=True)).status_code == 409
        assert not requests
        result = (await post(**approval)).json()
        assert result["provider"] == "deepseek" and not result["requires_approval"]
        assert result["reply"] == "Arch Linux[1] es una distribución.\n\nFuentes web:\n[1] Sitio oficial\n" + URL
        assert (await post(**approval)).json() == result
        assert len(requests) == 1
        sent = requests[0]
        assert str(sent.url) == API.url + "/chat/completions"
        assert sent.headers["authorization"] == "Bearer test-key"
        payload = json.loads(sent.content)
        assert payload["model"] == API.model
        assert payload["tools"] == [{"type": "deepseek_web_search"}]
        assert payload["messages"][1:] == [{"role": "user", "content": QUERY}]
        assert "privado" not in str(payload)

        async def check_context(turns):
            assert [t["content"] for t in turns] == ["privado", "Prueba local: privado", "hola"]
            return "hola", "neutral"

        monkeypatch.setattr(provider.local, "complete", check_context)
        assert (await post(request_id="after", message="hola")).is_success


async def test_cancel_and_missing_config_do_not_send(remote):
    requests, _ = remote
    provider = RoutedProvider(API, API)
    request = {"session_id": "s", "request_id": "r", "message": "busca en internet Arch Linux"}
    async with AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore") as client:
        review = (await client.post("/v1/chat", json=request)).json()
        assert "misma API" in review["approval_reason"]
        request["approval_id"] = review["approval_id"]
        for choice in ["cancel", "search"]:
            result = await client.post("/v1/chat", json={**request, "decision": choice})
            assert "cancelada" in result.json()["reply"]
        provider.external = None
        for text, error in [("/web", "invalid_request"), ("/web noticias", "external_not_configured")]:
            result = await client.post("/v1/chat", json={"session_id": "s", "request_id": "next", "message": text})
            assert result.json()["error"]["code"] == error
    assert not requests


@pytest.mark.parametrize("provider", ["gemini", "gpt", "grok"])
async def test_other_native_tools(remote, provider):
    requests, result = remote
    api = ExternalProvider(API.url, "model", "key", provider)
    if provider == "gemini":
        result["data"] = {"candidates": [{
            "content": {"parts": [{"text": "interno", "thought": True}, {"text": QUERY}]},
            "groundingMetadata": {"groundingChunks": [{"web": {"uri": URL}}]},
        }]}
    else:
        text = {"type": "output_text", "text": QUERY}
        result["data"] = {"output": [
            {"type": "web_search_call", "status": "completed"},
            {"type": "message", "content": [text]},
        ]}
        if provider == "gpt":
            text["annotations"] = [{"type": "url_citation", **SOURCE, "end_index": len(QUERY)}]
        else:
            result["data"]["citations"] = [URL]
    answer = await web_search(api, QUERY)
    assert answer.startswith(QUERY) and answer.endswith(URL) and "interno" not in answer
    request = requests[0]
    payload = json.loads(request.content)
    if provider == "gemini":
        assert request.url.path.endswith("/models/model:generateContent")
        assert request.headers["x-goog-api-key"] == "key"
        assert payload["tools"] == [{"googleSearch": {}}]
        assert payload["contents"] == [{"role": "user", "parts": [{"text": QUERY}]}]
    else:
        assert request.url.path.endswith("/responses") and payload["store"] is False
        assert payload["tools"] == [{"type": "web_search"}]
        assert payload["input"][1:] == [{"role": "user", "content": QUERY}]


async def test_sources_fallback_and_unverified_search(remote):
    _, result = remote
    message = result["data"]["choices"][0]["message"]
    message["annotations"] = None
    assert (await web_search(API, QUERY)).endswith(URL)
    message["server_tool_calls"][0]["calls"][0]["status"] = "failed"
    message["annotations"] = [{"type": "url_citation", "url_citation": SOURCE}]
    with pytest.raises(ProviderError, match="fuentes"):
        await web_search(API, QUERY)


@pytest.mark.parametrize(("status", "code"), [
    (401, "external_auth"), (429, "provider_unavailable"), (400, "model_missing"),
    ("timeout", "timeout"), (200, "invalid_response"),
])
async def test_errors_never_pass_through_provider_content(remote, status, code):
    _, result = remote
    result.update(status=status, data={"error": "test-key"})
    with pytest.raises(ProviderError) as exc:
        await web_search(API, QUERY)
    assert exc.value.code == code and "test-key" not in exc.value.message
