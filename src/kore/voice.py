"""Local microphone worker. Only the panel owns the chat and approval tokens."""
import json
import os
from pathlib import Path
import secrets
import select
import signal
import subprocess
import sys
import time


_MODEL = "vosk-model-small-es-0.42"
_DICTATION_GAP = 1.2
_RECORD = [
    "pw-record", "--raw", "--rate", "16000", "--channels", "1", "--format", "s16",
    "--properties", "application.name=Kore", "-",
]
# The Spanish dictionary spells /kore/ "core". Include competing words so the
# decoder doesn't have to force everything it hears into a valid command.
_WAKE = ["oye core", "hoy", "como", "con", "por", "que", "quiero", "[unk]"]
_DIGITS = "tres cuatro cinco seis siete ocho".split()
_CODES = [f"apruebo {a} {b}" for a in _DIGITS for b in _DIGITS]
_REVIEW = _CODES + [
    "rechazo", "no apruebo", "yo no apruebo", "nunca apruebo", "jamás apruebo",
    "si", "sí", "cero", "uno", "dos", "nueve", "[unk]",
]


def _emit(event: str, **fields) -> None:
    print(json.dumps({"event": event, **fields}), flush=True)


def _recognize(mode: str, result: dict, phrase: str) -> dict | None:
    text = result.get("text", "").strip()
    if not text:
        return None
    if mode == "dictate":
        return {"event": "message", "text": text}
    words = result.get("result", [])
    if not words or any(w["conf"] < 0.85 for w in words):
        return None
    if mode == "wake" and text == "oye core":
        return {"event": "wake"}
    if mode == "review":
        if text == "rechazo":
            return {"event": "reject"}
        if text == phrase and phrase in _CODES:
            return {"event": "approve"}
    return None


def _session_active() -> bool:
    session = os.environ.get("XDG_SESSION_ID")
    if not session:
        raise RuntimeError(
            "No pude identificar la sesión gráfica para comprobar si está bloqueada."
        )
    try:
        info = subprocess.check_output(
            ["loginctl", "show-session", session, "-p", "Active", "-p", "LockedHint"],
            text=True, timeout=2, stderr=subprocess.DEVNULL,
        ).splitlines()
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("No pude verificar la sesión con loginctl.") from exc
    return "Active=yes" in info and "LockedHint=no" in info


def _listen(vosk, model, audio, control) -> None:
    # Each change discards the unfinished utterance. The panel also checks the
    # epoch on delivery, including when two consecutive dialogs look identical.
    pending = b""
    decoder = None
    mode = "pause"
    epoch = 0
    phrase = ""
    ready = False
    dictation_parts: list[str] = []
    dictation_deadline: float | None = None
    while True:
        if dictation_deadline is not None and time.monotonic() >= dictation_deadline:
            text = " ".join(dictation_parts)
            if text and _session_active():
                _emit("message", epoch=epoch, text=text)
                decoder = None
            dictation_parts.clear()
            dictation_deadline = None
            continue
        timeout = 8
        if dictation_deadline is not None:
            timeout = min(timeout, max(0, dictation_deadline - time.monotonic()))
        readable, _, _ = select.select([control, audio], [], [], timeout)
        if control in readable:
            chunk = os.read(control.fileno(), 4096)
            if not chunk:
                return
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                command = json.loads(line)
                mode, epoch = command["mode"], command["epoch"]
                decoder = None
                dictation_parts.clear()
                dictation_deadline = None
                if mode == "dictate":
                    decoder = vosk.KaldiRecognizer(model, 16000)
                elif mode in ("wake", "review"):
                    grammar = _WAKE if mode == "wake" else _REVIEW
                    decoder = vosk.KaldiRecognizer(
                        model, 16000, json.dumps(grammar, ensure_ascii=False)
                    )
                    decoder.SetWords(True)
                if mode == "review":
                    phrase = secrets.choice([code for code in _CODES if code != phrase])
                ready = False
            # Throw away audio queued before the new context was established.
            while select.select([audio], [], [], 0)[0]:
                if not os.read(audio.fileno(), 65536):
                    raise RuntimeError("Se perdió el micrófono de PipeWire.")
            continue
        if not readable:
            if dictation_deadline is not None:
                continue
            raise RuntimeError("Sin audio de PipeWire. Comprueba la entrada predeterminada.")
        chunk = os.read(audio.fileno(), 3200)
        if not chunk:
            raise RuntimeError("No hay entrada de audio. Revisa PipeWire y el micrófono.")
        if not ready:
            _emit("ready", epoch=epoch, phrase=phrase if mode == "review" else "")
            ready = True
        if decoder and decoder.AcceptWaveform(chunk):
            event = _recognize(mode, json.loads(decoder.Result()), phrase)
            if mode == "dictate":
                if event:
                    dictation_parts.append(event["text"])
                    dictation_deadline = time.monotonic() + _DICTATION_GAP
                continue
            if event and _session_active():
                _emit(epoch=epoch, **event)
                decoder = None  # Wait for the panel to select the next mode.


def main() -> None:
    try:
        import vosk
    except (ImportError, OSError):
        _emit("error", text="Falta Vosk. Instala el extra voice de Kore.")
        return
    path = Path(os.getenv("KORE_VOICE_MODEL", Path(sys.prefix) / "share/kore" / _MODEL))
    if not (path / "am/final.mdl").is_file():
        _emit("error", text="Falta el modelo de español. Revisa KORE_VOICE_MODEL.")
        return
    vosk.SetLogLevel(-1)
    try:
        model = vosk.Model(str(path))
    except Exception:
        _emit("error", text="No pude cargar el modelo de voz en español.")
        return

    def stop(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, stop)
    try:
        with subprocess.Popen(_RECORD, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as recorder:
            try:
                _listen(vosk, model, recorder.stdout, sys.stdin.buffer)
            finally:
                recorder.terminate()
    except FileNotFoundError:
        _emit("error", text="Falta pw-record. Instala las herramientas de PipeWire.")
    except RuntimeError as exc:
        _emit("error", text=str(exc))
    except Exception:
        _emit("error", text="Error de reconocimiento. Revisa el modelo y la entrada de audio.")
