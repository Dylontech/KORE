"""Microphone worker. Dictation is transcribed by the API; Vosk only handles the
wake phrase and spoken approvals, so idle audio never leaves the computer.

Only the panel owns the chat and approval tokens."""
import json
import os
import secrets
import select
import signal
import struct
import subprocess
import sys
from pathlib import Path

import httpx

from .ducking import Ducker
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


def _session_active(session: str | None = None) -> bool:
    session = session or os.environ.get("XDG_SESSION_ID")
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


def _check_speech(client: httpx.Client | None) -> None:
    # Read the selection before each capture, including after a settings change.
    try:
        if client is None:
            raise RuntimeError("No se encontró el servicio de voz.")
        response = client.get("/v1/stt", timeout=1)
        response.raise_for_status()
        data = response.json()
        enabled = data["enabled"] is True
        client.headers["x-kore-stt-revision"] = data["revision"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        raise RuntimeError("No pude comprobar la API de voz. Revisa kored.") from exc
    if not enabled:
        raise RuntimeError("Configura la API de voz en ⚙ → Voz y audio.")


class AudioSegment:
    """Bound a single API utterance by level and silence."""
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


def _listen(vosk, model, audio, control, speech=None, ducker=None) -> None:
    # Each change discards the unfinished utterance. The panel also checks the
    # epoch on delivery, including when two consecutive dialogs look identical.
    pending = b""
    decoder = None
    mode = "pause"
    epoch = 0
    phrase = ""
    ready = False
    segment = None
    while True:
        readable, _, _ = select.select([control, audio], [], [], 8)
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
                segment = None
                ready = False
                if ducker and mode != "dictate":
                    ducker.restore()
                if mode == "pause" or (mode == "wake" and command.get("manual")):
                    continue
                if mode == "dictate":
                    _check_speech(speech)
                    if ducker:
                        ducker.lower()
                    segment = AudioSegment()
                    continue
                if vosk is None:
                    vosk, model = _load_vosk()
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
            raise RuntimeError("Sin audio de PipeWire. Comprueba la entrada predeterminada.")
        chunk = os.read(audio.fileno(), 3200)
        if not chunk:
            raise RuntimeError("No hay entrada de audio. Revisa PipeWire y el micrófono.")
        if not ready:
            _emit("ready", epoch=epoch, phrase=phrase if mode == "review" else "")
            ready = True
        if segment is not None:
            if segment.feed(chunk):
                utterance = segment.utterance()
                segment = None  # Never upload twice for the same epoch.
                if ducker:
                    ducker.restore()  # The user finished talking.
                if not utterance:
                    _emit("dictation_failed", epoch=epoch, text="No detecté voz. Inténtalo de nuevo.")
                elif _session_active() and not select.select([control], [], [], 0)[0]:
                    _emit("transcribing", epoch=epoch)
                    text = _remote_text(speech, utterance)
                    if _session_active():
                        if text:
                            _emit("message", epoch=epoch, text=text)
                        else:
                            _emit("dictation_failed", epoch=epoch,
                                  text="Falló la API de voz. Revisa la conexión, el modelo y la clave.")
                del utterance
            continue
        if decoder and decoder.AcceptWaveform(chunk):
            event = _recognize(mode, json.loads(decoder.Result()), phrase)
            if event and _session_active():
                _emit(epoch=epoch, **event)
                decoder = None  # Wait for the panel to select the next mode.


def _load_vosk():
    try:
        import vosk
    except (ImportError, OSError) as exc:
        raise RuntimeError("Falta Vosk para «Oye Kore». Instala el extra voice o dicta con 🎙.") from exc
    path = Path(os.getenv("KORE_VOICE_MODEL", Path(sys.prefix) / "share/kore" / _MODEL))
    if not (path / "am/final.mdl").is_file():
        raise RuntimeError("Falta el modelo de Vosk para «Oye Kore». Revisa KORE_VOICE_MODEL o dicta con 🎙.")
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
                ducker = Ducker()
                try:
                    _listen(None, None, recorder.stdout, sys.stdin.buffer, speech, ducker)
                finally:
                    ducker.close()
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
