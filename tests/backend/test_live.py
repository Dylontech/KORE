import asyncio
import json
import os
import subprocess
import sys

import httpx
import pytest

from kore import hyprland
from kore.api import create_app
from kore.config import Settings, SpeechOutput, ToolSources, save_speech_output, save_tool_sources
from kore.providers import ExternalProvider, ProviderError, RoutedProvider
from kore.tts import MAX_SPOKEN, sentences, speakable
from tests.backend.test_tools import WINDOWS, _client, asks
from tests.backend.test_tts import worker  # noqa: F401


class Stream(httpx.AsyncByteStream):
    def __init__(self, pieces, fails=False):
        self.pieces, self.fails = pieces, fails

    async def __aiter__(self):
        for piece in self.pieces:
            yield f"data: {json.dumps(piece)}\n\n".encode()
        if self.fails:
            raise httpx.ReadError("cortado")
        yield b": comentario\n\ndata: [DONE]\n\n"


def deltas(*texts):
    return [{"choices": [{"delta": {"content": text}}]} for text in texts]


@pytest.fixture
def api(monkeypatch):
    queue, requests = [], []

    def respond(request):
        requests.append((str(request.url), json.loads(request.content)))
        answer = queue.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        stream = answer if isinstance(answer, Stream) else Stream(answer)
        return httpx.Response(200, headers={"content-type": "text/event-stream; charset=utf-8"}, stream=stream)
    monkeypatch.setattr("kore.providers.httpx.AsyncClient", lambda **options: _client(
        transport=httpx.MockTransport(respond), **options))
    return queue, requests


def provider(name="gpt"):
    return ExternalProvider("https://api.example.com/v1", "modelo", "clave", name)


async def follow(name="gpt"):
    events = []
    reply = await provider(name).complete([{"role": "user", "content": "Hola"}], on_event=events.append)
    assert events[0] == {"event": "start"}
    return reply, [event.get("text") or event["emotion"] for event in events[1:]]


@pytest.mark.parametrize("texts, events, reply", [
    (["Ho", "la ", "Ana"], ["Ho", "la ", "Ana"], ("Hola Ana", "neutral")),
    (["[emo", "ción: aleg", "ría]", "\n", "¡Listo", "!"], ["happy", "¡Listo", "!"], ("¡Listo!", "happy")),
    (["<th", "ink>secreto", "</think>", "\n[emoción: duda] ", "No sé"], ["doubtful", "No sé"], ("No sé", "doubtful")),
    (["[", "1] es una nota"], ["[1] es una nota"], ("[1] es una nota", "neutral")),
    (["**", "Hola**"], ["**Hola**"], ("**Hola**", "neutral")),
    (["<b>hola</b>"], ["<b>hola</b>"], ("<b>hola</b>", "neutral")),
])
async def test_the_mark_and_the_thoughts_are_never_shown(api, texts, events, reply):
    queue, requests = api
    queue.append(deltas(*texts))
    assert await follow() == (reply, events)
    assert requests[0][1]["stream"] is True


async def test_gemini_format(api):
    queue, requests = api
    queue.append([{"candidates": [{"content": {"parts": [{"text": "pienso", "thought": True}]}}]},
                  {"candidates": [{"content": {"parts": [{"text": "[emoción: pena] Lo"}]}}]},
                  {"candidates": [{"content": {"parts": [{"text": " siento"}]}, "finishReason": "STOP"}]}, {"usageMetadata": {}}])
    assert await follow("gemini") == (("Lo siento", "sad"), ["sad", "Lo", " siento"])
    assert requests[0][0].endswith("/models/modelo:streamGenerateContent?alt=sse")


async def test_an_api_that_ignores_the_stream_still_answers(api):
    api[0].append(httpx.Response(200, json={"choices": [{"message": {"content": "Hola"}}]}))
    events = []
    assert await provider().complete([], on_event=events.append) == ("Hola", "neutral") and not events


@pytest.mark.parametrize("answer, code", [
    (Stream(deltas("Hola"), fails=True), "provider_unavailable"), ([{"error": {"message": "x"}}], "provider_unavailable"),
    ([], "invalid_response"), (httpx.Response(401), "external_auth"), (httpx.Response(200, text="<html>"), "invalid_response"),
])
async def test_an_interrupted_answer_is_an_error(api, answer, code):
    api[0].append(answer)
    with pytest.raises(ProviderError) as error:
        await provider().complete([], on_event=lambda _: None)
    assert error.value.code == code


def call(index, **function):
    return {"choices": [{"delta": {"tool_calls": [{"index": index, "function": function}
                                                 | ({"id": f"c{index}"} if "name" in function else {})]}}]}


async def test_tool_calls_arrive_in_pieces(api):
    api[0].append([{"choices": [{"delta": {"reasoning_content": "a"}}]}, {"choices": [{"delta": {"reasoning_content": "b"}}]},
                   *deltas("Voy a ver."), call(0, name="uno", arguments=""), call(0, arguments='{"x"'),
                   call(1, name="dos", arguments="{}"), call(0, arguments=": 1}")])
    step = await provider().step([], prompt="", tools=[], on_event=lambda _: None)
    assert [(c.id, c.name, c.arguments) for c in step.calls] == [("c0", "uno", {"x": 1}), ("c1", "dos", {})]
    assert step.echo["reasoning_content"] == "ab" and step.echo["content"] == "Voy a ver."


async def lines(source="voice", **body):
    external = provider()
    app = create_app(RoutedProvider(external, external, Settings(provider="gpt")))
    async with _client(transport=httpx.ASGITransport(app=app), base_url="http://kore") as panel:
        response = await panel.post("/v1/chat", json={
            "session_id": "p", "request_id": "r", "message": "Hola", "source": source, "stream": True, **body})
    return [json.loads(line) for line in response.text.splitlines()]


@pytest.mark.parametrize("read_private", [False, True])
async def test_private_text_is_only_spoken_with_consent(api, monkeypatch, read_private):
    save_speech_output(SpeechOutput(True, 0.5, read_private))
    save_tool_sources(ToolSources(windows=True))
    monkeypatch.setattr(hyprland, "_query", lambda *_: WINDOWS)
    asked = asks("consultar_ventanas")["tool_calls"][0]
    api[0].extend([[*deltas("Déjame ver."), {"choices": [{"delta": {"tool_calls": [asked]}}]}], deltas("Tienes kitty.")])
    *events, last = await lines()
    assert [event["event"] for event in events] == ["start", "text", "start", "text"]
    volume = 0.5 if read_private else None
    assert events[1]["speak_volume"] == 0.5 and events[3]["speak_volume"] == volume == last["speak_volume"]
    assert last["ok"] and last["reply"] == "Tienes kitty." and "private" not in str(events)


async def test_what_is_written_is_not_spoken(api):
    save_speech_output(SpeechOutput(True, 0.5, True))
    api[0].append(deltas("Hola"))
    *events, last = await lines("text")
    assert events[1]["speak_volume"] is None and last["speak_volume"] is None


async def test_the_last_line_tells_the_error(api):
    api[0].append(Stream(deltas("Ho"), fails=True))
    *events, last = await lines()
    assert events[1]["text"] == "Ho"
    assert last["ok"] is False and last["error"]["code"] == "provider_unavailable" and last["error"]["retryable"]
    assert (await lines(message="mis rutinas"))[0]["ok"]  # Without the API there is only one line.


@pytest.mark.parametrize("text", [
    "Hola, **Ana**. ¿Qué tal? Bien.", "# Título\n\n- uno\n- [ ] dos\n1. tres", "Usa `ls`:\n```bash\nrm -rf x. y\n```\nListo.",
    "Antes.\n```\nsin cerrar. nada", "| a. b | c |\n|---|---|\nFin.", "Mira [Arch. Linux](https://archlinux.org) hoy.",
    "~~~\n```\nx\n~~~\nYa.", "```\nsolo código\n```", "Sin punto final",
])
@pytest.mark.parametrize("size", [1, 3, 1000])
def test_sentences_say_the_same_as_the_whole_text(text, size):
    pieces = [text[i:i + size] for i in range(0, len(text), size)]
    assert " ".join(sentences(iter(pieces))) == speakable(text)


def test_a_sentence_is_ready_before_the_next_one_is_written():
    pieces = iter(["Hola. ", "Adiós."])
    said = sentences(pieces)
    assert next(said) == "Hola." and next(pieces) == "Adiós."
    long = list(sentences(iter(["Una frase completa y normal. "] * 40)))
    assert len(long) > 5 and len(" ".join(long)) <= MAX_SPOKEN
    assert len("".join(sentences(iter(["palabra "] * 200)))) <= MAX_SPOKEN + 1


def test_the_worker_speaks_before_the_reply_ends(worker):  # noqa: F811
    start, path = worker
    process = start()

    def send(**message):
        process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
    send(volume=0.5, stream=True)
    send(text="Hola **Ana**. Y")
    heard = path / "heard"
    for _ in range(200):
        if heard.exists() and heard.read_bytes():
            break
        subprocess.run(["sleep", "0.05"], check=True)
    assert heard.read_bytes().strip(b"\0") == b"Hola Ana." and process.poll() is None
    send(text=" adiós.")
    send(end=True)
    process.communicate(timeout=10)
    assert process.returncode == 0 and heard.read_bytes().replace(b"\0", b"") == "Hola Ana.Y adiós.".encode()


async def test_the_bridge_passes_each_line_at_once(tmp_path):
    (tmp_path / "kore").mkdir()

    async def serve(reader, writer):
        await reader.readuntil(b"}")
        writer.write(b"HTTP/1.1 200 OK\r\nconnection: close\r\n\r\n" + b'{"event":"text","text":"Ho"}\n')
        await writer.drain()
        await released.wait()
        writer.write('{"ok":false,"error":{"message":"ñ"}}\n'.encode())
        writer.close()
    released = asyncio.Event()
    async with await asyncio.start_unix_server(serve, tmp_path / "kore/kored.sock"):
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "kore.korectl", "chat", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path)})
        process.stdin.write(b'{"stream":true}\n')
        first = await asyncio.wait_for(process.stdout.readline(), 15)
        assert json.loads(first)["text"] == "Ho" and not released.is_set()
        released.set()
        assert "ñ" in (await process.stdout.read()).decode() and await process.wait() == 1
