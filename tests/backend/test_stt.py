import io
import wave

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.config import Settings, load_settings
from kore.providers import FakeProvider, RoutedProvider
from kore.stt import MAX_BYTES

PCM = b"\x01\x02" * 3200
SILENT = {"enabled": False, "volume": 0.8, "read_private": False}
HEADERS = {"content-type": "application/octet-stream"}


@pytest.fixture
def speech(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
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


async def test_speech_is_separate_from_chat_and_sends_only_bounded_wav(speech):
    app = create_app(FakeProvider())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as client:
        status = (await client.get("/v1/stt")).json()
        assert status["enabled"]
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
    ("KORE_STT_MODEL", ""), ("KORE_STT_URL", "http://speech.invalid"),
])
async def test_disabled_or_misconfigured_speech_never_uploads(speech, monkeypatch, variable, value):
    monkeypatch.setenv(variable, value)
    app = create_app(FakeProvider())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://kore") as client:
        status = (await client.get("/v1/stt")).json()
        assert not status["enabled"]
        assert (await client.post("/v1/stt", content=PCM, headers=HEADERS)).status_code == 403
    assert not speech


def service(settings):
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(settings)
    return AsyncClient(transport=ASGITransport(app=create_app(provider)), base_url="http://kore")


async def test_audio_settings_are_independent_persistent_and_destination_bound(speech, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("KORE_PROVIDER", raising=False)
    audio = {"model": "voice-1", "endpoint": "https://audio.invalid/transcribe"}
    settings = Settings(provider="deepseek", external_model="chat-0", advanced_provider="gpt",
                        advanced_model="chat-1", advanced_url="https://chat.invalid")
    async with service(settings) as client:
        before = (await client.get("/v1/stt")).json()
        result = await client.put("/v1/stt", json={**audio, "api_key": "test-key"})
        assert result.is_success and "test-key" not in result.text
        assert result.json()["speech"] == {**audio, "api_key_set": True, "output": SILENT}
        chat = (await client.get("/v1/settings")).json()
        assert chat["model"] == "chat-0" and chat["advanced_model"] == "chat-1"
        assert not (tmp_path / "kore/config.toml").exists()
        assert not speech
        # A dictation captured for the old destination must not reach the new one.
        stale = {**HEADERS, "x-kore-stt-revision": before["revision"]}
        assert (await client.post("/v1/stt", content=PCM, headers=stale)).status_code == 403
        assert not speech
        assert (await client.put("/v1/settings", json={"provider": "fake"})).is_success
    assert (tmp_path / "kore/speech.toml").stat().st_mode & 0o777 == 0o600
    assert "test-key" not in (tmp_path / "kore/config.toml").read_text()
    async with service(load_settings()) as client:
        assert (await client.get("/v1/stt")).json()["enabled"]
        assert (await client.get("/v1/settings")).json()["speech"] == {**audio, "api_key_set": True, "output": SILENT}
        assert (await client.put("/v1/stt", json=audio)).is_success
        assert (await client.post("/v1/stt", content=PCM, headers=HEADERS)).is_success
        assert len(speech) == 1 and str(speech[0].url) == audio["endpoint"]
        assert speech[0].headers["authorization"] == "Bearer test-key"
        assert b"voice-1" in speech[0].content
        for change in ({"model": "voice-2"}, {"endpoint": "https://other.invalid/stt"}):
            await client.put("/v1/stt", json={**audio, "api_key": "test-key"})
            changed = await client.put("/v1/stt", json={**audio, **change})
            assert not changed.json()["speech"]["api_key_set"]
            assert (await client.post("/v1/stt", content=PCM, headers=HEADERS)).is_success
            assert "authorization" not in speech[-1].headers
        assert (await client.put("/v1/stt", json={})).is_success
    async with service(load_settings()) as client:
        assert not (await client.get("/v1/stt")).json()["enabled"]
        assert (await client.post("/v1/stt", content=PCM, headers=HEADERS)).status_code == 403


async def test_legacy_key_never_written_by_panel(speech, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    async with service(Settings(provider="fake")) as client:
        data = (await client.get("/v1/settings")).json()["speech"]
        assert data.pop("api_key_set") and data.pop("output") == SILENT and "private" not in str(data)
        result = await client.put("/v1/stt", json=data)
        assert result.json()["speech"]["api_key_set"]
        assert "private" not in (tmp_path / "kore/speech.toml").read_text()
        assert (await client.post("/v1/stt", content=PCM, headers=HEADERS)).is_success
        assert speech[0].headers["authorization"] == "Bearer private"


@pytest.mark.parametrize("change", [
    {"mode": "local"}, {"model": " "}, {"endpoint": ""}, {"endpoint": "http://insecure.invalid"},
    {"endpoint": "https://name:secret@server.invalid"}, {"api_key": "a\nb"}, {"provider": "gpt"},
])
async def test_invalid_voice_settings_leave_previous_target_intact(speech, tmp_path, monkeypatch, change):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    async with service(Settings(provider="fake")) as client:
        data = {"model": "audio", "endpoint": "https://voice.invalid", **change}
        result = await client.put("/v1/stt", json=data)
        assert result.status_code == 422 and "secret" not in result.text
        assert (await client.get("/v1/settings")).json()["speech"]["model"] == "test-audio"
        assert not list(tmp_path.iterdir()) and not speech


async def test_deepseek_needs_no_model_and_ignores_retired_mode(speech, tmp_path):
    (tmp_path / "kore").mkdir()
    (tmp_path / "kore/speech.toml").write_text(
        'mode = "api"\nendpoint = "https://api.deepseek.com/v1/tools/asr"\nmodel = ""\napi_key = "k"\n'
    )
    async with service(Settings(provider="fake")) as client:
        assert (await client.get("/v1/stt")).json()["enabled"]
        assert (await client.post("/v1/stt", content=PCM, headers=HEADERS)).json()["text"] == "abre Steam"
    assert speech[0].headers["authorization"] == "Bearer k" and b'name="model"' not in speech[0].content
