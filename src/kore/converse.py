"""One spoken conversation: the daemon says what to do, this worker speaks and listens.

Each command gets exactly one reply. The microphone is open only while an answer is expected."""
import json
import os
import select
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path

from . import tts, voice

ANSWER_LIMIT = 8  # Seconds to answer a question.
TAIL = 0.3  # Let the echo of the last word fade before listening.
CONFIDENCE = 0.85


@contextmanager
def _microphone():
    with subprocess.Popen(voice._RECORD, env=voice._child_environment(), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as recorder:
        try:
            yield recorder.stdout
        finally:
            recorder.terminate()


def _chunks(audio, limit: float):
    """Audio until the limit. Losing the microphone is an error, never an answer."""
    end = time.monotonic() + limit
    while (left := end - time.monotonic()) > 0:
        if not select.select([audio], [], [], left)[0]:
            return
        chunk = os.read(audio.fileno(), 3200)
        if not chunk:
            raise RuntimeError("No hay entrada de audio. Revisa PipeWire y el micrófono.")
        yield chunk


def _meaning(result: dict, words: dict[str, str]) -> str:
    heard = result.get("result", [])
    if not heard or any(word["conf"] < CONFIDENCE for word in heard):
        return ""
    return words.get(result.get("text", "").strip(), "")


def installed() -> bool:
    """Whether the voice and the recognizer are here, without loading them."""
    share = Path(sys.prefix) / "share/kore"
    return (find_spec("piper_tts") is not None and find_spec("vosk") is not None
            and Path(os.getenv("KORE_TTS_MODEL", share / tts._MODEL)).is_file()
            and (Path(os.getenv("KORE_VOICE_MODEL", share / voice._MODEL)) / "am/final.mdl").is_file())


class Worker:
    def __init__(self):
        self.piper = self.vosk = self.model = None
        self.speech = voice._speech_client()

    def check(self) -> dict:
        """Load everything before the first word. Dictation is optional."""
        self.piper = tts._load_voice()
        self.vosk, self.model = voice._load_vosk()
        try:
            voice._check_speech(self.speech)
        except RuntimeError:
            return {"dictation": False}
        return {"dictation": True}

    def say(self, text: str, volume: float, limit: int = tts.MAX_SPOKEN) -> dict:
        tts.speak(text, volume, self.piper, limit)
        time.sleep(TAIL)
        return {}

    def play(self, path: str, volume: float) -> dict:
        with subprocess.Popen(
            ["pw-play", "--volume", f"{volume:.2f}", "--properties", "application.name=Kore", path],
            env=voice._child_environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as player:
            try:
                code = player.wait()
            finally:
                player.kill()
        time.sleep(TAIL)
        return {"played": code == 0}

    def choose(self, words: dict[str, str]) -> dict:
        """The meaning of one of the given phrases, recognized on this computer. Empty when unsure."""
        decoder = self.vosk.KaldiRecognizer(self.model, 16000, json.dumps([*words, "[unk]"], ensure_ascii=False))
        decoder.SetWords(True)
        with _microphone() as audio:
            for chunk in _chunks(audio, ANSWER_LIMIT):
                if decoder.AcceptWaveform(chunk) and (found := _meaning(json.loads(decoder.Result()), words)):
                    return {"answer": found}
        return {"answer": _meaning(json.loads(decoder.FinalResult()), words)}

    def dictate(self) -> dict:
        voice._check_speech(self.speech)
        segment = voice.AudioSegment()
        with _microphone() as audio:
            for chunk in _chunks(audio, 16):
                if segment.feed(chunk):
                    break
        utterance = segment.utterance()
        if not utterance or not voice._session_active():
            return {"text": ""}
        text = voice._remote_text(self.speech, utterance)
        if text is None:
            raise RuntimeError("Falló la API de voz.")
        return {"text": text}


def main() -> None:
    def stop(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, stop)
    worker = Worker()
    while line := sys.stdin.readline(1_000_001):
        try:
            command = json.loads(line)
            action = command.pop("action")
            if action not in {"check", "say", "play", "choose", "dictate"}:
                raise ValueError(action)
            if not voice._session_active():
                voice._emit("locked")
                continue
            voice._emit("done", **getattr(worker, action)(**command))
        except (ValueError, KeyError, TypeError):
            voice._emit("error", text="Petición de voz no válida.")
        except FileNotFoundError:
            voice._emit("error", text="Faltan pw-play o pw-record. Instala las herramientas de PipeWire.")
        except RuntimeError as exc:
            voice._emit("error", text=str(exc))
        except Exception:  # noqa: BLE001 - Vosk raises plain Exception.
            voice._emit("error", text="Error de reconocimiento. Revisa el modelo y la entrada de audio.")
