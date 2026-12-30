import json
import math
import os
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from kore.api import create_app
from kore.commands import CommandAction
from kore.config import SpeechOutput, config_path, load_speech_output
from kore.core import Approval, ConversationStore
from kore.providers import FakeProvider
from kore.tts import MAX_SPOKEN, mouth_shapes, speakable

SPEECH = {"model": "", "endpoint": "", "api_key": ""}
ON = {"enabled": True, "volume": 0.5, "read_private": False}


@pytest.mark.parametrize(("text", "spoken"), [
    ("Hola, **Ana**.", "Hola, Ana."),
    ("# Título\n\n- uno\n- [ ] dos\n1. tres", "Título. uno. dos. 1. tres."),
    ("Usa `ls` así:\n```bash\nrm -rf x\n```\nListo.", "Usa ls así: Listo."),
    ("Antes.\n```\nsin cerrar", "Antes."),
    ("Mira [Arch](https://archlinux.org) [1](https://a.b) o https://x.y/z.", "Mira Arch o."),
    ("| a | b |\n|---|---|\n| 1 | 2 |", ""),
    ("snake_case vale 3 * 4 😀", "snake_case vale 3 4."),
    ("```\nsolo código\n```", ""),
])
def test_speakable_drops_what_only_works_on_screen(text, spoken):
    assert speakable(text) == spoken


def test_long_replies_stop_at_a_sentence():
    text = speakable("Una frase completa y normal. " * 40)
    assert len(text) <= MAX_SPOKEN and text.endswith("normal.")
    assert len(speakable("palabra " * 200)) <= MAX_SPOKEN + 1


@pytest.fixture
def worker(tmp_path):
    """The real worker with a synthetic Piper, player and session."""
    (tmp_path / "piper_tts.py").write_text("""
import os, time
from types import SimpleNamespace
class PiperVoice:
    config = SimpleNamespace(sample_rate=22050)
    @classmethod
    def load(cls, path): return cls()
    def synthesize(self, text):
        if os.getenv("TONE"):
            for _ in range(2): yield SimpleNamespace(audio_int16_bytes=bytes.fromhex("0020" * 100 + "00e0" * 100) * 110)
            return
        yield SimpleNamespace(audio_int16_bytes=text.encode())
        if os.getenv("SLOW"): time.sleep(20)
""")
    for name, body in (
        ("pw-play", f"echo $$ > {tmp_path}/pid; echo \"$@\" > {tmp_path}/args; exec cat > {tmp_path}/heard"),
        ("loginctl", "echo Active=yes; echo LockedHint=${LOCKED:-no}"),
    ):
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / name).chmod(0o700)
    model = tmp_path / "voz.onnx"
    model.touch()
    Path(f"{model}.json").touch()

    def start(**env):
        return subprocess.Popen(
            [sys.executable, "-m", "kore.korectl", "speak"], text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env={**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), *sys.path]),
                 "PATH": f"{tmp_path}:{os.environ['PATH']}", "XDG_SESSION_ID": "1",
                 "KORE_TTS_MODEL": str(model), **env})
    return start, tmp_path


REQUEST = json.dumps({"text": "Hola **Ana**.", "volume": 0.5}) + "\n"


def test_worker_plays_clean_text_at_the_chosen_volume(worker):
    start, path = worker
    out, _ = start().communicate(REQUEST, timeout=20)
    assert out == "" and (path / "heard").read_text() == "Hola Ana."
    assert "--rate 22050" in (path / "args").read_text() and "--volume 0.50" in (path / "args").read_text()


def tone(*parts, seconds=0.4, rate=22050):
    samples = (sum(level * math.sin(2 * math.pi * hertz * i / rate) for hertz, level in parts)
               for i in range(int(seconds * rate)))
    return b"".join(struct.pack("<h", int(8000 * value)) for value in samples)


def test_the_mouth_follows_the_vowels_and_closes_in_silence():
    pytest.importorskip("numpy")
    audio = (tone((300, 1), (900, 0.7), (1300, 0.3), (2500, 0.15)) + tone((300, 1), (2700, 0.05))
             + tone((300, 1), (700, 0.1), (900, 0.1)) + tone())
    shapes = mouth_shapes(audio, 22050)
    assert [shapes["vowels"][i] for i in (5, 15, 25)] == ["a", "i", "u"]
    assert min(shapes["levels"][1:28]) > "3" and set(shapes["levels"][32:]) == {"0"}
    assert mouth_shapes(b"abc", 22050) is None


def test_worker_announces_when_each_sentence_moves_the_mouth(worker):
    pytest.importorskip("numpy")
    start, _ = worker
    out, _ = start(TONE="1").communicate(REQUEST, timeout=20)
    first, second = map(json.loads, out.splitlines())
    assert first["event"] == second["event"] == "mouth"
    assert len(first["vowels"]) == len(first["levels"]) > 20
    assert first["delay"] < 0.1 and 0.5 < second["delay"] < 1.1  # The second waits for the first.


def test_worker_is_silent_when_locked_and_explains_a_missing_voice(worker):
    start, path = worker
    assert start(LOCKED="yes").communicate(REQUEST, timeout=20)[0] == ""
    out, _ = start(KORE_TTS_MODEL="/no/existe").communicate(REQUEST, timeout=20)
    assert "Falta la voz de Piper" in json.loads(out)["text"]
    assert "no válida" in json.loads(start().communicate("nada\n", timeout=20)[0])["text"]
    assert not (path / "heard").exists()


def test_silencing_kills_the_player_in_the_middle_of_a_sentence(worker):
    start, path = worker
    process = start(SLOW="1")
    process.stdin.write(REQUEST)
    process.stdin.flush()
    deadline = time.monotonic() + 15
    while not (path / "heard").exists() or not (path / "heard").read_text():
        assert time.monotonic() < deadline
        time.sleep(0.02)
    process.send_signal(signal.SIGTERM)
    process.communicate(timeout=3)
    with pytest.raises(ProcessLookupError):
        os.kill(int((path / "pid").read_text()), 0)


async def chat(client, number, message, source="voice"):
    reply = await client.post("/v1/chat", json={
        "session_id": "s", "request_id": f"r{number}", "message": message, "source": source})
    assert reply.status_code == 200, reply.text
    return reply.json()["speak_volume"]


async def test_only_enabled_dictation_is_spoken_and_private_replies_need_consent():
    async with AsyncClient(transport=ASGITransport(app=create_app(FakeProvider())), base_url="http://kore") as client:
        assert await chat(client, 1, "hola") is None  # Off by default.
        saved = await client.put("/v1/stt", json={**SPEECH, "output": ON})
        assert saved.json()["speech"]["output"] == ON
        assert await chat(client, 2, "hola") == 0.5
        assert await chat(client, 3, "hola", "text") is None
        assert await chat(client, 4, "mis recordatorios") is None
        # An older client that does not know the option leaves it unchanged.
        assert (await client.put("/v1/stt", json=SPEECH)).json()["speech"]["output"] == ON
        await client.put("/v1/stt", json={**SPEECH, "output": {**ON, "read_private": True}})
        assert await chat(client, 5, "mis recordatorios") == 0.5
        bad = await client.put("/v1/stt", json={**SPEECH, "output": {**ON, "volume": 2}})
        assert bad.status_code == 422
    assert load_speech_output() == SpeechOutput(True, 0.5, True)
    path = config_path().with_name("tts.toml")
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text("enabled = 'yes'")
    assert load_speech_output() == SpeechOutput()


@pytest.mark.parametrize("sudo_only", [False, True])
async def test_command_output_is_private(monkeypatch, sudo_only):
    monkeypatch.setattr(CommandAction, "apply", lambda *_, **__: "salida")
    store = ConversationStore(FakeProvider(), sudo_only=sudo_only)

    async def route(_id, _session, request_id, message, *_):
        return Approval(request_id, message, local_action=CommandAction(command="id"))

    monkeypatch.setattr(store, "_route", route)
    result = await store.chat("s", "r", "ejecuta id")
    if not sudo_only:
        await store.chat("s", "r", "ejecuta id", approval_id=result.token, decision="command")
    assert store.private("s", "r")
