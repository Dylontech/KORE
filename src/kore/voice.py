"""Local microphone worker. Only the panel owns the chat and approval tokens."""
import json
import os
import secrets
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .stt import MAX_BYTES, TIMEOUT

_MODEL = "vosk-model-small-es-0.42"
_DICTATION_GAP = 1.2
_RECORD = [
    "pw-record", "--raw", "--rate", "16000", "--channels", "1", "--format", "s16",
    "--properties", "application.name=Kore", "-",
]
# The Spanish dictionary spells /kore/ "core". Include competing words so the
# decoder doesn't have to force everything it hears into a valid command.
_WAKE = ["oye core", "hoy", "como", "con", "por", "que", "quiero", "[unk]"]
_DIGITS = ["tres", "cuatro", "cinco", "seis", "siete", "ocho"]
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


def _child_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("KORE_")}


def _session_active() -> bool:
    session = os.environ.get("XDG_SESSION_ID")
    if not session:
        raise RuntimeError(
            "No pude identificar la sesión gráfica para comprobar si está bloqueada."
        )
    try:
        info = subprocess.check_output(
            ["loginctl", "show-session", session, "-p", "Active", "-p", "LockedHint"],
            env=_child_environment(), text=True, timeout=2, stderr=subprocess.DEVNULL,
        ).splitlines()
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("No pude verificar la sesión con loginctl.") from exc
    return "Active=yes" in info and "LockedHint=no" in info


def _speech_client() -> httpx.Client | None:
    # Only kored knows the destination and credentials. Keep local dictation
    # available if the daemon is absent or predates hybrid voice.
    runtime = os.getenv("XDG_RUNTIME_DIR")
    if not runtime:
        return None
    transport = httpx.HTTPTransport(uds=str(Path(runtime) / "kore/kored.sock"))
    client = httpx.Client(transport=transport, base_url="http://kore", timeout=TIMEOUT + 1)
    try:
        response = client.get("/v1/stt", timeout=1)
        if response.is_success and response.json().get("enabled") is True:
            return client
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    client.close()
    return None


def _remote_text(client, pcm: bytes) -> str | None:
    try:
        response = client.post("/v1/stt", content=pcm, headers={"content-type": "application/octet-stream"})
        response.raise_for_status()
        text = response.json()["text"]
        if isinstance(text, str) and 0 < len(text.strip()) <= 2000:
            return text.strip()
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass
    return None


def _listen(vosk, model, audio, control, speech=None) -> None:
    # Each change discards the unfinished utterance. The panel also checks the
    # epoch on delivery, including when two consecutive dialogs look identical.
    pending = b""
    decoder = None
    mode = "pause"
    epoch = 0
    phrase = ""
    ready = False
    dictation_parts: list[str] = []
    pcm = bytearray()
    audio_end = 0
    uncertain = False
    dictation_deadline: float | None = None
    while True:
        if dictation_deadline is not None and time.monotonic() >= dictation_deadline:
            text = " ".join(dictation_parts)
            if text and _session_active():
                fields = {}
                if (speech is not None and uncertain and audio_end
                        and not select.select([control], [], [], 0)[0]):
                    _emit("transcribing", epoch=epoch)
                    remote = _remote_text(speech, bytes(pcm[:audio_end]))
                    fields["transcription"] = "remote" if remote else "local_fallback"
                    text = remote or text
                if not fields or _session_active():
                    _emit("message", epoch=epoch, text=text, **fields)
                decoder = None
            pcm.clear()
            audio_end = 0
            uncertain = False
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
                pcm.clear()
                audio_end = 0
                uncertain = False
                dictation_deadline = None
                if mode == "dictate":
                    decoder = vosk.KaldiRecognizer(model, 16000)
                    decoder.SetWords(True)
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
            _emit("ready", epoch=epoch, phrase=phrase if mode == "review" else "",
                  **({"hybrid": True} if speech is not None else {}))
            ready = True
        if decoder and mode == "dictate" and speech is not None and len(pcm) <= MAX_BYTES:
            pcm.extend(chunk)
        if decoder and decoder.AcceptWaveform(chunk):
            result = json.loads(decoder.Result())
            event = _recognize(mode, result, phrase)
            if mode == "dictate":
                if event:
                    dictation_parts.append(event["text"])
                    audio_end = len(pcm) if len(pcm) <= MAX_BYTES else 0
                    # Only known low confidence can trigger a paid request.
                    uncertain |= any(w.get("conf", 1) < 0.80 for w in result.get("result", []))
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
    except Exception:  # noqa: BLE001 - Vosk 0.3.45 raises plain Exception on model failure.
        _emit("error", text="No pude cargar el modelo de voz en español.")
        return

    def stop(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, stop)
    try:
        with subprocess.Popen(_RECORD, env=_child_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as recorder:
            try:
                speech = _speech_client()
                try:
                    _listen(vosk, model, recorder.stdout, sys.stdin.buffer, speech)
                finally:
                    if speech is not None:
                        speech.close()
            finally:
                recorder.terminate()
    except FileNotFoundError:
        _emit("error", text="Falta pw-record. Instala las herramientas de PipeWire.")
    except RuntimeError as exc:
        _emit("error", text=str(exc))
    except Exception:  # noqa: BLE001 - Vosk also raises plain Exception on waveform errors.
        _emit("error", text="Error de reconocimiento. Revisa el modelo y la entrada de audio.")
