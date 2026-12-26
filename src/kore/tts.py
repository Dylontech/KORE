"""Speech output worker. Piper runs on this computer; no text or audio leaves it."""
import json
import os
import re
import signal
import subprocess
import sys
import threading
from contextlib import suppress
from pathlib import Path

from .voice import _child_environment, _emit, _session_active

_MODEL = "es_AR-daniela-high.onnx"
MAX_SPOKEN = 400


def speakable(text: str, limit: int = MAX_SPOKEN) -> str:
    """The start of a reply as plain sentences, without what only makes sense on screen."""
    text = re.sub(r"^ {0,3}(```|~~~).*?(?:^ {0,3}\1[^\n]*$|\Z)", "\n", text, flags=re.DOTALL | re.MULTILINE)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[\d+\](?:\([^)]*\))?", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<?https?://[^\s>]+>?", "", text)
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("|") or re.fullmatch(r"[-*_=\s|:]*", line):
            continue
        line = re.sub(r"^(?:>\s*)*(?:#{1,6}\s+|[-*+]\s+(?:\[[ xX]\]\s+)?)?", "", line)
        line = re.sub(r"\*\*|__|~~|`|(?<!\w)[*_]|[*_](?!\w)", "", line)
        line = "".join(c for c in line if c.isprintable() and not 0x1F000 <= ord(c) <= 0x1FAFF)
        line = re.sub(r"\s+([.,;:!?])", r"\1", " ".join(line.split()))
        if re.search(r"\w", line):
            # Items and headings need a pause of their own.
            lines.append(line if line[-1] in ".,;:!?…" else line + ".")
    text = " ".join(lines)
    if len(text) <= limit:
        return text
    cut = text[:limit + 1]
    ends = [match.end() for match in re.finditer(r"[.!?…](?=\s)", cut)]
    return cut[:ends[-1]] if ends else cut.rsplit(" ", 1)[0][:limit] + "…"


def _load_voice():
    try:
        from piper_tts import PiperVoice
    except (ImportError, OSError) as exc:
        raise RuntimeError("Falta Piper para hablar. Instala el extra tts.") from exc
    path = Path(os.getenv("KORE_TTS_MODEL", Path(sys.prefix) / "share/kore" / _MODEL))
    if not path.is_file() or not Path(f"{path}.json").is_file():
        raise RuntimeError("Falta la voz de Piper. Revisa KORE_TTS_MODEL o el README.")
    try:
        return PiperVoice.load(path)
    except Exception as exc:  # onnxruntime raises its own exception types.
        raise RuntimeError("No pude cargar la voz de Piper.") from exc


def speak(text: str, volume: float, voice=None, limit: int = MAX_SPOKEN) -> None:
    text = speakable(text, limit)
    if not text or not _session_active():
        return
    voice = voice or _load_voice()
    with subprocess.Popen(
        ["pw-play", "--raw", "--rate", str(voice.config.sample_rate), "--channels", "1",
         "--format", "s16", "--volume", f"{volume:.2f}",
         "--properties", "application.name=Kore", "-"],
        env=_child_environment(), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as player:
        failures = []

        def feed():
            try:
                for chunk in voice.synthesize(text):
                    player.stdin.write(chunk.audio_int16_bytes)
                    player.stdin.flush()
            except Exception as exc:  # noqa: BLE001 - Inference errors have no common base class.
                failures.append(exc)
            finally:
                with suppress(OSError):
                    player.stdin.close()

        # Python delivers SIGTERM only between calls of the main thread, and one
        # sentence is a single long call. Waiting here keeps silence immediate.
        threading.Thread(target=feed, daemon=True).start()
        try:
            code = player.wait()
        except SystemExit:
            player.kill()
            player.wait()
            os._exit(0)  # Do not wait for the unfinished sentence.
    if code or any(isinstance(exc, OSError) for exc in failures):
        raise RuntimeError("PipeWire no pudo reproducir la voz.")
    if failures:
        raise RuntimeError("No pude generar la voz.") from failures[0]


def main() -> None:
    def stop(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, stop)
    try:
        request = json.loads(sys.stdin.readline(1_000_001))
        speak(str(request["text"]), min(1.0, max(0.0, float(request["volume"]))))
    except (ValueError, KeyError, TypeError):
        _emit("error", text="Petición de voz no válida.")
    except FileNotFoundError:
        _emit("error", text="Falta pw-play. Instala las herramientas de PipeWire.")
    except RuntimeError as exc:
        _emit("error", text=str(exc))
