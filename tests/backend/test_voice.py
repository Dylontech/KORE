import json
import os
from types import SimpleNamespace

import httpx
import pytest

from kore import voice


def result(text, confidence=1.0):
    return {"text": text, "result": [{"word": w, "conf": confidence} for w in text.split()]}


def test_wake_only_accepts_the_exact_phrase():
    assert voice._recognize("wake", result("oye core"), "") == {"event": "wake"}
    for text in ("", "hola", "oye", "hoy core", "oye core abre la terminal"):
        assert voice._recognize("wake", result(text), "") is None
    assert not voice._recognize("wake", result("oye core", 0.65), "")
    assert not voice._recognize("dictate", result("apruebo cinco tres"), "apruebo cinco tres")
    assert not voice._recognize("pause", result("oye core"), "")


def test_review_only_accepts_current_exact_phrase():
    phrase = "apruebo cinco tres"
    assert voice._recognize("review", result(phrase), phrase) == {"event": "approve"}
    assert voice._recognize("review", result("rechazo"), phrase) == {"event": "reject"}
    for text in ("sí", "no", "apruebo", "no " + phrase, phrase + " no", "apruebo tres cinco",
                 "[unk] " + phrase, "oye core", "rechazo todo"):
        assert voice._recognize("review", result(text), phrase) is None
    assert not voice._recognize("review", result(phrase, 0.8), phrase)
    assert not voice._recognize("review", {"text": phrase}, phrase)


def test_locked_or_inactive_session(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_ID", "42")
    for info, expected in (("Active=yes\nLockedHint=no", True), ("Active=no\nLockedHint=no", False),
                           ("Active=yes\nLockedHint=yes", False), ("", False)):
        monkeypatch.setattr(voice.subprocess, "check_output", lambda *a, info=info, **kw: info)
        assert voice._session_active() is expected


def test_session_must_be_identifiable(monkeypatch):
    monkeypatch.delenv("XDG_SESSION_ID", raising=False)
    with pytest.raises(RuntimeError, match="comprobar si está bloqueada"):
        voice._session_active()


def test_worker_only_uploads_dictation_and_consumes_once(monkeypatch):
    emitted, sent = [], []
    monkeypatch.setattr(voice, "_emit", lambda event, **kw: emitted.append(dict(event=event, **kw)))
    monkeypatch.setattr(voice, "_session_active", lambda: True)
    monkeypatch.setattr(voice.secrets, "choice", lambda codes: codes[0])

    class Decoder:
        def __init__(self, model, rate, grammar):
            assert grammar  # Vosk never transcribes free speech.

        def SetWords(self, enabled):
            assert enabled

        def AcceptWaveform(self, data):
            self.text = data.decode()
            return True

        def Result(self):
            return json.dumps(result(self.text))

    control, audio = SimpleNamespace(fileno=lambda: 1), SimpleNamespace(fileno=lambda: 2)
    voiced, silence = b"\x00\x10" * 1600, bytes(3200)
    stream = iter([
        (control, b'{"mode":"wake","epoch":1}\n'), (audio, b"hola"), (audio, b"oye core"),
        (audio, b"oye core"), (control, b'{"mode":"dictate","epoch":2}\n'),
        (audio, voiced), *[(audio, silence)] * 20,
        (control, b'{"mode":"pause","epoch":3}\n{"mode":"review","epoch":4}\n'),
        (audio, b"si"), (audio, b"apruebo tres tres"), (audio, b"rechazo"),
        (control, b""),
    ])

    def select(readers, writers, errors, timeout):
        if timeout == 0:
            return [], [], []
        source, data = next(stream)
        monkeypatch.setattr(os, "read", lambda fd, size: data)
        return [source], [], []

    def transcribe(request):
        if request.method == "GET":
            return httpx.Response(200, json={"enabled": True, "revision": "1"})
        sent.append(request.content)
        return httpx.Response(200, json={"text": "abre Steam"})

    monkeypatch.setattr(voice.select, "select", select)
    with httpx.Client(transport=httpx.MockTransport(transcribe), base_url="http://kore") as client:
        voice._listen(SimpleNamespace(KaldiRecognizer=Decoder), None, audio, control, client)
    # Neither the wake word nor an approval phrase is part of the upload.
    assert len(sent) == 1 and sent[0].strip(b"\x00") in voiced
    assert emitted == [
        {"event": "ready", "epoch": 1, "phrase": ""},
        {"event": "wake", "epoch": 1},
        {"event": "ready", "epoch": 2, "phrase": ""},
        {"event": "transcribing", "epoch": 2},
        {"event": "message", "epoch": 2, "text": "abre Steam"},
        {"event": "ready", "epoch": 4, "phrase": "apruebo tres tres"},
        {"event": "approve", "epoch": 4},
    ]


@pytest.mark.parametrize("case", ["success", "offline", "locked", "cancelled", "silent"])
def test_manual_dictation_without_vosk(monkeypatch, case):
    events, calls = [], []
    control, audio = SimpleNamespace(fileno=lambda: 1), SimpleNamespace(fileno=lambda: 2)
    silence = bytes(3200)
    voiced = b"\x00\x10" * 1600
    stream = iter([
        (control, b'{"mode":"wake","manual":true,"epoch":1}\n'), (audio, silence),
        (control, b'{"mode":"dictate","epoch":2}\n'),
        (audio, silence if case == "silent" else voiced),
        *([(control, b'{"mode":"pause","epoch":3}\n')] if case == "cancelled" else []),
        *[(audio, silence)] * 150, (control, b""),
    ])

    def select(readers, writers, errors, timeout):
        if timeout == 0:
            return [], [], []
        source, data = next(stream)
        monkeypatch.setattr(os, "read", lambda fd, size: data)
        return [source], [], []

    def handle(request):
        if request.method == "GET":
            return httpx.Response(200, json={"enabled": True, "revision": "target"})
        calls.append(request)
        if case == "offline":
            raise httpx.ReadTimeout("offline")
        return httpx.Response(200, json={"text": "abre la terminal"})

    monkeypatch.setattr(voice.select, "select", select)
    monkeypatch.setattr(voice, "_load_vosk", lambda: pytest.fail("No se debe cargar Vosk"))
    monkeypatch.setattr(voice, "_session_active", lambda: case != "locked")
    monkeypatch.setattr(voice, "_emit", lambda event, **kw: events.append((event, kw)))
    volume = []
    ducker = SimpleNamespace(lower=lambda: volume.append("low"),
                             restore=lambda: volume.append("back at " + (events[-1][0] if events else "start")))
    with httpx.Client(transport=httpx.MockTransport(handle), base_url="http://kore") as client:
        voice._listen(None, None, audio, control, client, ducker)
    # Low from the start of the dictation until the user stops talking, not until the API answers.
    assert volume == ["back at start", "low", "back at ready"]
    if case in {"success", "offline"}:
        assert len(calls) == 1 and calls[0].content == voiced + silence * 2
        assert calls[0].headers["x-kore-stt-revision"] == "target"
        assert events[-2][0] == "transcribing"
    else:
        assert not calls
    if case == "success":
        assert events[-1] == ("message", {"epoch": 2, "text": "abre la terminal"})
    else:
        assert all(event != "message" for event, _ in events)
        if case in {"offline", "silent"}:
            assert events[-1][0] == "dictation_failed"


def test_api_segment_caps_audio_and_handles_fragmented_frames():
    segment = voice.AudioSegment()
    assert not segment.feed(b"\x01")
    assert segment.feed(b"\x22" * voice.MAX_BYTES)
    assert len(segment.utterance()) == voice.MAX_BYTES


def test_dictation_needs_a_configured_api():
    with pytest.raises(RuntimeError, match="kored"):
        voice._check_speech(None)

    def disabled(request):
        return httpx.Response(200, json={"enabled": False, "revision": "1"})

    with (httpx.Client(transport=httpx.MockTransport(disabled), base_url="http://kore") as client,
          pytest.raises(RuntimeError, match="Voz y audio")):
        voice._check_speech(client)
