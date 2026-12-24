import json
import os
from types import SimpleNamespace

import httpx
import pytest

from kore import voice
from kore.config import SpeechSettings, save_speech_settings


def result(text, confidence=1.0):
    return {"text": text, "result": [{"word": w, "conf": confidence} for w in text.split()]}


def test_wake_and_dictation_are_separate():
    assert voice._recognize("wake", result("oye core"), "") == {"event": "wake"}
    for text in ("", "hola", "oye", "hoy core", "oye core abre la terminal"):
        assert voice._recognize("wake", result(text), "") is None
    assert not voice._recognize("wake", result("oye core", 0.65), "")
    assert voice._recognize("dictate", result("apruebo cinco tres"), "") == {
        "event": "message", "text": "apruebo cinco tres",
    }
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


@pytest.mark.parametrize(("hybrid", "confidence", "online", "locked"), [
    (False, 0.25, True, False), (True, 1.0, True, False), (True, 0.25, True, False),
    (True, 0.25, False, False), (True, 0.25, True, True),
])
def test_worker_switches_context_and_consumes_once(monkeypatch, tmp_path, hybrid, confidence, online, locked):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    emitted = []
    def emit(event, **fields):
        emitted.append(dict(event=event, **fields))

    monkeypatch.setattr(voice, "_emit", emit)
    sessions = iter([True, not locked, True, True])
    monkeypatch.setattr(voice, "_session_active", lambda: next(sessions))
    monkeypatch.setattr(voice.secrets, "choice", lambda codes: codes[0])

    class Decoder:
        def __init__(self, model, rate, grammar=None):
            self.grammar = grammar

        def SetWords(self, enabled):
            assert enabled

        def AcceptWaveform(self, data):
            self.text = data.decode()
            return True

        def Result(self):
            return json.dumps(result(self.text, confidence if self.text == "clone hero" else 1.0))

    control, audio = SimpleNamespace(fileno=lambda: 1), SimpleNamespace(fileno=lambda: 2)
    stream = iter([
        (control, b'{"mode":"wake","epoch":1}\n'), (audio, b"hola"), (audio, b"oye core"),
        (audio, b"oye core"), (control, b'{"mode":"dictate","epoch":2}\n'),
        (audio, b"abre steam"), (audio, b"clone hero"), (audio, b"y chrome"), (None, None),
        (control, b'{"mode":"pause","epoch":3}\n{"mode":"review","epoch":4}\n'),
        (audio, b"si"), (audio, b"apruebo tres tres"), (audio, b"rechazo"),
        (control, b""),
    ])
    now = [0.0]
    monkeypatch.setattr(voice.time, "monotonic", lambda: now[0])

    def select(readers, writers, errors, timeout):
        if timeout == 0:
            return [], [], []
        source, data = next(stream)
        if source is None:
            now[0] += timeout
            return [], [], []
        monkeypatch.setattr(os, "read", lambda fd, size: data)
        return [source], [], []

    monkeypatch.setattr(voice.select, "select", select)
    sent = []

    def transcribe(request):
        if request.method == "GET":
            return httpx.Response(200, json={"enabled": True, "mode": "hybrid", "revision": "1"})
        assert request.headers["x-kore-stt-revision"] == "1"
        sent.append(request.content)
        if not online:
            raise httpx.ReadTimeout("no network")
        return httpx.Response(200, json={"text": "abre Steam, Clone Hero y Chrome"})

    with httpx.Client(transport=httpx.MockTransport(transcribe), base_url="http://kore") as client:
        voice._listen(SimpleNamespace(KaldiRecognizer=Decoder), None, audio, control,
                      client if hybrid else None)
    expected = [
        {"event": "ready", "epoch": 1, "phrase": ""},
        {"event": "wake", "epoch": 1},
        {"event": "ready", "epoch": 2, "phrase": ""},
    ]
    message = {"event": "message", "epoch": 2, "text": "abre steam clone hero y chrome"}
    if hybrid and confidence < 0.8 and not locked:
        # Neither the wake word nor an approval phrase is part of the upload.
        assert sent == [b"abre steamclone heroy chrome"]
        expected.append({"event": "transcribing", "epoch": 2})
        message["transcription"] = "remote" if online else "local_fallback"
        if online:
            message["text"] = "abre Steam, Clone Hero y Chrome"
    else:
        assert not sent
    if not locked:
        expected.append(message)
    expected.extend([
        {"event": "ready", "epoch": 4, "phrase": "apruebo tres tres"},
        {"event": "approve", "epoch": 4},
    ])
    for event in expected:
        if event["event"] == "ready":
            event["speech_mode"] = "hybrid" if hybrid and event["epoch"] == 2 else "local"
    assert emitted == expected


@pytest.mark.parametrize("case", ["success", "offline", "locked", "cancelled", "silent"])
def test_manual_api_dictation_without_vosk(monkeypatch, case):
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
            return httpx.Response(200, json={"enabled": True, "mode": "api", "revision": "target"})
        calls.append(request)
        if case == "offline":
            raise httpx.ReadTimeout("offline")
        return httpx.Response(200, json={"text": "abre la terminal"})

    monkeypatch.setattr(voice.select, "select", select)
    monkeypatch.setattr(voice, "_load_vosk", lambda: pytest.fail("No se debe cargar Vosk"))
    monkeypatch.setattr(voice, "_session_active", lambda: case != "locked")
    monkeypatch.setattr(voice, "_emit", lambda event, **kw: events.append((event, kw)))
    with httpx.Client(transport=httpx.MockTransport(handle), base_url="http://kore") as client:
        voice._listen(None, None, audio, control, client)
    assert events[1][1]["speech_mode"] == "api"
    if case in {"success", "offline"}:
        assert len(calls) == 1 and calls[0].content == voiced + silence * 2
        assert calls[0].headers["x-kore-stt-revision"] == "target"
        assert events[-2][0] == "transcribing"
    else:
        assert not calls
    if case == "success":
        assert events[-1] == ("message", {"epoch": 2, "text": "abre la terminal", "transcription": "remote"})
    else:
        assert all(event != "message" for event, _ in events)
        if case in {"offline", "silent"}:
            assert events[-1][0] == "dictation_failed"


def test_api_segment_caps_audio_and_handles_fragmented_frames():
    segment = voice.AudioSegment()
    assert not segment.feed(b"\x01")
    assert segment.feed(b"\x22" * voice.MAX_BYTES)
    assert len(segment.utterance()) == voice.MAX_BYTES


def test_missing_daemon_does_not_downgrade_api_only(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert voice._speech_mode(None) == "local"
    save_speech_settings(SpeechSettings("hybrid", "https://audio.invalid", "test"))
    assert voice._speech_mode(None) == "local"
    save_speech_settings(SpeechSettings("api", "https://audio.invalid", "test"))
    with pytest.raises(RuntimeError, match="kored"):
        voice._speech_mode(None)
