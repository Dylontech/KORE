"""Local microphone worker. Only the panel owns the chat and approval tokens."""
import json
import os
import secrets
import select
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .config import load_speech_settings
from .stt import MAX_BYTES, SAMPLE_RATE, TIMEOUT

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
    runtime = os.getenv("XDG_RUNTIME_DIR")
    if not runtime:
        return None
    transport = httpx.HTTPTransport(uds=str(Path(runtime) / "kore/kored.sock"))
    return httpx.Client(transport=transport, base_url="http://kore", timeout=TIMEOUT + 1)


def _speech_mode(client: httpx.Client | None) -> str:
    # Read the selection before each capture, including after a settings change.
    try:
        if client is None:
            raise RuntimeError("No se encontró el servicio de voz.")
        response = client.get("/v1/stt", timeout=1)
        response.raise_for_status()
        data = response.json()
        mode = data.get("mode", "hybrid" if data.get("enabled") else "local")
        if mode == "local":
            return mode
        if mode in ("api", "hybrid") and data.get("enabled") is True:
            client.headers["x-kore-stt-revision"] = data.get("revision", "")
            return mode
    except (httpx.HTTPError, ValueError, AttributeError, TypeError, RuntimeError) as exc:
        # Preserve offline dictation, but don't silently use Vosk in API-only mode.
        saved = load_speech_settings()
        if saved is None or saved.mode != "api":
            return "local"
        raise RuntimeError("No pude comprobar el modo de dictado. Revisa kored.") from exc
    raise RuntimeError("Revisa el modelo y la dirección en Configuración → Voz.")


class AudioSegment:
    """Bound a single API utterance by level and silence, without a local STT model."""
    FRAME = SAMPLE_RATE * 2 // 50  # 20 ms, mono s16le
    GAP = int(_DICTATION_GAP * 50)

    def __init__(self):
        self.pcm = bytearray()
        self.frames = self.voiced = self.first = self.last = 0

    def feed(self, chunk: bytes) -> bool:
        self.pcm.extend(chunk[:MAX_BYTES - len(self.pcm)])
        while (self.frames + 1) * self.FRAME <= len(self.pcm):
            start = self.frames * self.FRAME
            self.frames += 1
            frame = self.pcm[start:start + self.FRAME]
            energy = sum(x * x for (x,) in struct.iter_unpack("<h", frame))
            if energy >= 250**2 * (self.FRAME // 2):
                if not self.voiced:
                    self.first = self.frames - 1
                self.voiced += 1
                self.last = self.frames
            elif self.frames - self.last >= self.GAP:
                if self.voiced >= 4:
                    return True
                self.voiced = 0  # Ignore isolated clicks.
        return len(self.pcm) == MAX_BYTES

    def utterance(self) -> bytes:
        if self.voiced < 4:
            return b""
        # Leave a little context around the speech, not the whole wait for it.
        return bytes(self.pcm[max(0, self.first - 12) * self.FRAME:(self.last + 10) * self.FRAME])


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
    speech_mode = "local"
    segment = None
    dictation_deadline: float | None = None
    while True:
        if dictation_deadline is not None and time.monotonic() >= dictation_deadline:
            text = " ".join(dictation_parts)
            if text and _session_active():
                fields = {}
                if (speech_mode == "hybrid" and uncertain and audio_end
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
                segment = None
                speech_mode = _speech_mode(speech) if mode == "dictate" else "local"
                ready = False
                if mode == "pause" or (mode == "wake" and command.get("manual")):
                    continue
                if speech_mode == "api":
                    segment = AudioSegment()
                    continue
                if vosk is None:
                    vosk, model = _load_vosk()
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
                  speech_mode=speech_mode)
            ready = True
        if segment is not None:
            if segment.feed(chunk):
                utterance = segment.utterance()
                segment = None  # Never upload twice for the same epoch.
                if not utterance:
                    _emit("dictation_failed", epoch=epoch, text="No detecté voz. Inténtalo de nuevo.")
                elif _session_active() and not select.select([control], [], [], 0)[0]:
                    _emit("transcribing", epoch=epoch)
                    remote = _remote_text(speech, utterance)
                    if _session_active():
                        if remote:
                            _emit("message", epoch=epoch, text=remote, transcription="remote")
                        else:
                            _emit("dictation_failed", epoch=epoch,
                                  text="Falló la API de voz. Revisa la conexión, el modelo y la clave.")
                del utterance
            continue
        if decoder and speech_mode == "hybrid" and len(pcm) <= MAX_BYTES:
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


def _load_vosk():
    try:
        import vosk
    except (ImportError, OSError) as exc:
        raise RuntimeError("Falta Vosk. Instala el extra voice o usa el dictado manual 100 % API.") from exc
    path = Path(os.getenv("KORE_VOICE_MODEL", Path(sys.prefix) / "share/kore" / _MODEL))
    if not (path / "am/final.mdl").is_file():
        raise RuntimeError("Falta el modelo de Vosk. Revisa KORE_VOICE_MODEL o usa el dictado manual 100 % API.")
    vosk.SetLogLevel(-1)
    try:
        return vosk, vosk.Model(str(path))
    except Exception as exc:  # Vosk 0.3.45 raises plain Exception on model failure.
        raise RuntimeError("No pude cargar el modelo de voz en español.") from exc


def main() -> None:
    def stop(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, stop)
    try:
        with subprocess.Popen(_RECORD, env=_child_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as recorder:
            try:
                speech = _speech_client()
                try:
                    _listen(None, None, recorder.stdout, sys.stdin.buffer, speech)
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
