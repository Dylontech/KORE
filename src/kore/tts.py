"""Speech output worker. Piper runs on this computer; no text or audio leaves it."""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from functools import partial
from itertools import chain
from pathlib import Path

from .voice import _child_environment, _emit, _session_active

_MODEL = "es_AR-daniela-high.onnx"
MAX_SPOKEN = 400
_MOUTH_STEP = 0.04
_PAUSE = 0.12
_PLAYER_DELAY = 0.06  # Measured: pw-play needs this long before the first sample.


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


_SENTENCE_END = re.compile(r"[.!?…]+[\"'»)*_]*\s")


def sentences(pieces, limit: int = MAX_SPOKEN):
    """What to say of a reply that is still being written, sentence by sentence, up to the same length."""
    held, spoken, fence, fresh = "", 0, "", True  # fresh: held starts a line.
    for piece in chain(pieces, [None]):
        held += piece or ""
        while held:
            line = held.find("\n") + 1
            whole = fence or (fresh and re.match(r" {0,3}(?:`{1,3}|~{1,3}|\||$)", held))
            if whole:  # Code, a table, or something that could still be one: only a whole line tells.
                end = line
            else:
                stop = next((found.end() for found in _SENTENCE_END.finditer(held)
                             if not re.fullmatch(r"\s*\d+\.\s", held[:found.end()])
                             and held.count("[", 0, found.end()) <= held.count("]", 0, found.end())), 0)
                end = min(filter(None, (line, stop)), default=0)
            if not end:
                if piece is not None:
                    break
                end = len(held)
            part, held = held[:end], held[end:]
            mark = re.match(r" {0,3}(```|~~~)", part) if fresh or fence else None
            fresh = part.endswith("\n")
            if fence:
                fence = "" if mark and mark[1] == fence else fence
                continue
            if mark:
                fence = mark[1]
                continue
            text = speakable(part, limit)
            if not text:
                continue
            if spoken and spoken + len(text) > limit:
                return
            spoken += len(text) + 1
            yield text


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


def mouth_shapes(audio: bytes, rate: int) -> dict | None:
    """The vowel and opening (0 to 9) of each step of 16-bit mono audio."""
    try:
        import numpy as np  # Piper brings it.
    except ImportError:
        return None
    samples = np.frombuffer(audio[:len(audio) // 2 * 2], np.int16) / 32768
    hop, size = int(rate * _MOUTH_STEP), int(rate * 0.046)
    count = len(samples) // hop
    if not count:
        return None
    padded = np.pad(samples, size)
    starts = np.arange(count) * hop + size + (hop - size) // 2
    power = np.abs(np.fft.rfft(padded[starts[:, None] + np.arange(size)] * np.hanning(size))) ** 2
    pitch = np.fft.rfftfreq(size, 1 / rate)

    def band(low, high):
        return power[:, (pitch >= low) & (pitch < high)].sum(axis=1) + 1e-12

    # Rough formants: an open jaw raises the first one and a tongue at the front, the second.
    jaw = 10 * np.log10(band(600, 1100) / band(150, 600))
    back = 10 * np.log10(band(800, 1500) / band(1900, 3300))
    vowels = np.select([(back < 10) & (jaw > -16), back < 10, back < 17.5, jaw > -11], list("eiao"), "u")
    loud = np.sqrt(band(150, 4000))
    levels = np.clip((loud / loud.max()) ** 0.6 * 11 - 1.5, 0, 9).astype(int) if loud.max() > 1e-3 else [0] * count
    return {"step": _MOUTH_STEP, "vowels": "".join(vowels), "levels": "".join(map(str, levels))}


def speak(text, volume: float, voice=None, limit: int = MAX_SPOKEN, on_mouth=None) -> None:
    """Text, or an iterator with its pieces as they are written.

    on_mouth receives the mouth shapes of each sentence and the seconds until it sounds."""
    live = not isinstance(text, str)
    said = sentences(text, limit) if live else [spoken] if (spoken := speakable(text, limit)) else []
    if not said or not _session_active():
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
            ends = 0.0
            try:
                for chunk in chain.from_iterable(map(voice.synthesize, said)):
                    if on_mouth and (shapes := mouth_shapes(chunk.audio_int16_bytes, voice.config.sample_rate)):
                        now = time.monotonic()
                        starts = max(now + _PLAYER_DELAY, ends)
                        ends = starts + len(chunk.audio_int16_bytes) / 2 / voice.config.sample_rate
                        on_mouth(delay=round(starts - now, 3), **shapes)
                    player.stdin.write(chunk.audio_int16_bytes)
                    if live:  # The player holds the end of a sentence until more arrives.
                        player.stdin.write(bytes(int(voice.config.sample_rate * _PAUSE) * 2))
                        ends += _PAUSE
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


def _pieces():
    """The lines that follow a request with "stream", until one says that the reply ended."""
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("end"):
            return
        yield str(message["text"])


def main() -> None:
    def stop(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, stop)
    try:
        request = json.loads(sys.stdin.readline(1_000_001))
        speak(_pieces() if request.get("stream") is True else str(request["text"]), min(1.0, max(0.0, float(request["volume"]))),
              on_mouth=partial(_emit, "mouth"))
    except (ValueError, KeyError, TypeError):
        _emit("error", text="Petición de voz no válida.")
    except FileNotFoundError:
        _emit("error", text="Falta pw-play. Instala las herramientas de PipeWire.")
    except RuntimeError as exc:
        _emit("error", text=str(exc))
    sys.stdout.flush()
    os._exit(0)  # The thread that feeds the player may still be waiting for more text.
