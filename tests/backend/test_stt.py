import io
import wave

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.providers import FakeProvider
from kore.stt import MAX_BYTES

PCM = b"\x01\x02" * 3200
HEADERS = {"content-type": "application/octet-stream"}


@pytest.fixture
def speech(monkeypatch):
    monkeypatch.setenv("KORE_STT_FALLBACK", "1")
    monkeypatch.setenv("KORE_STT_URL", "https://speech.invalid/v1/audio/transcriptions")
    monkeypatch.setenv("KORE_STT_MODEL", "test-audio")
    monkeypatch.setenv("KORE_STT_API_KEY", "private")
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"text": "abre Steam"})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: AsyncClient(
        transport=httpx.MockTransport(respond), **kwargs,
    ))
    return calls


async def test_hybrid_is_separate_from_chat_and_sends_only_bounded_wav(speech):
    app = create_app(FakeProvider())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as client:
        assert (await client.get("/v1/stt")).json() == {"enabled": True}
        for data in (b"", b"x", b"x" * (MAX_BYTES + 2)):
            assert (await client.post("/v1/stt", content=data, headers=HEADERS)).status_code == 422
        assert (await client.post("/v1/stt", json={"text": "no"})).status_code == 422
        assert not speech
        result = await client.post("/v1/stt", content=PCM, headers=HEADERS)
        assert result.json() == {"ok": True, "text": "abre Steam"}
    assert len(speech) == 1
    request = speech[0]
    assert str(request.url) == "https://speech.invalid/v1/audio/transcriptions"
    assert request.headers["authorization"] == "Bearer private"
    assert b"test-audio" in request.content and b"private" not in request.content
    assert b"messages" not in request.content and b"history" not in request.content
    with wave.open(io.BytesIO(request.content[request.content.index(b"RIFF"):])) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) == (1, 16000, 2)
        assert wav.readframes(wav.getnframes()) == PCM


@pytest.mark.parametrize(("variable", "value"), [
    ("KORE_STT_FALLBACK", "0"), ("KORE_STT_MODEL", ""), ("KORE_STT_URL", "http://speech.invalid"),
])
async def test_disabled_or_misconfigured_speech_never_uploads(speech, monkeypatch, variable, value):
    monkeypatch.setenv(variable, value)
    app = create_app(FakeProvider())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as client:
        assert (await client.get("/v1/stt")).json() == {"enabled": False}
        assert (await client.post("/v1/stt", content=PCM, headers=HEADERS)).status_code == 403
    assert not speech
