"""Turn down the other programs while the user dictates, and give each one its volume back."""
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

LEVEL = 0.3  # Of the volume each program had.


def _run(*argv: str) -> str:
    return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, check=True, timeout=2).stdout


def _volume(stream: str) -> float:
    match = re.match(r"Volume: ([\d.]+)", _run("wpctl", "get-volume", stream))
    if not match:
        raise ValueError("volume")
    return float(match[1])


def _streams() -> list[str]:
    """What is playing, except Kore. Its volume stays: the general one belongs to the user."""
    found = []
    for item in json.loads(_run("pw-dump")):
        props = (item.get("info") or {}).get("props") or {}
        # The client of each stream has the same class, but no volume.
        if (str(item.get("type")).endswith(":Node") and props.get("media.class") == "Stream/Output/Audio"
                and props.get("application.name") != "Kore"):
            found.append(str(item["id"]))
    return found


class Ducker:
    """Works in one thread, in order: the microphone never waits. Failing here must not stop the dictation."""

    def __init__(self):
        self._worker = ThreadPoolExecutor(1)
        self._lowered: dict[str, tuple[float, float]] = {}  # Before and after.

    def lower(self) -> None:
        self._worker.submit(self._lower)

    def restore(self) -> None:
        self._worker.submit(self._restore)

    def close(self) -> None:
        self.restore()
        self._worker.shutdown()

    def _lower(self) -> None:
        if self._lowered:
            return
        try:
            streams = _streams()
        except (OSError, ValueError, KeyError, AttributeError, subprocess.SubprocessError):
            return
        for stream in streams:
            try:
                before = _volume(stream)
                after = round(before * LEVEL, 2)
                if after < before:
                    self._lowered[stream] = before, after  # First: a failed order may still have worked.
                    _run("wpctl", "set-volume", stream, f"{after:.2f}")
            except (OSError, ValueError, subprocess.SubprocessError):
                continue  # It closed meanwhile.

    def _restore(self) -> None:
        lowered, self._lowered = self._lowered, {}
        for stream, (before, after) in lowered.items():
            try:
                if abs(_volume(stream) - after) < 0.015:  # Otherwise the user changed it.
                    _run("wpctl", "set-volume", stream, f"{before:.2f}")
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
