import json
import os
from types import SimpleNamespace

import pytest

from kore import voice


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
        monkeypatch.setattr(voice.subprocess, "check_output", lambda *a, **kw: info)
        assert voice._session_active() is expected


def test_session_must_be_identifiable(monkeypatch):
    monkeypatch.delenv("XDG_SESSION_ID", raising=False)
    with pytest.raises(RuntimeError, match="comprobar si está bloqueada"):
        voice._session_active()


def test_worker_switches_context_and_consumes_once(monkeypatch):
    emitted = []
    def emit(event, **fields):
        emitted.append(dict(event=event, **fields))

    monkeypatch.setattr(voice, "_emit", emit)
    monkeypatch.setattr(voice, "_session_active", lambda: True)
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
            return json.dumps(result(self.text))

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
    voice._listen(SimpleNamespace(KaldiRecognizer=Decoder), None, audio, control)
    assert emitted == [
        {"event": "ready", "epoch": 1, "phrase": ""},
        {"event": "wake", "epoch": 1},
        {"event": "ready", "epoch": 2, "phrase": ""},
        {"event": "message", "epoch": 2, "text": "abre steam clone hero y chrome"},
        {"event": "ready", "epoch": 4, "phrase": "apruebo tres tres"},
        {"event": "approve", "epoch": 4},
    ]
