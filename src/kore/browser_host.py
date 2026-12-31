"""Started by Chrome for each account with the extension. Passes orders from the service, one at a time, through a private socket.

Only the standard library, and nothing may be printed: the output belongs to Chrome."""
import json
import os
import signal
import socket
import struct
import sys
import threading
from pathlib import Path
from queue import Empty, SimpleQueue

LIMIT = 1_000_000


def folder() -> Path:
    return Path(os.environ["XDG_RUNTIME_DIR"]) / "kore/browser"


def _read(stream) -> dict | None:
    header = stream.read(4)
    if len(header) < 4:
        return None
    size = struct.unpack("=I", header)[0]
    if size > LIMIT:
        return None
    data = stream.read(size)
    return json.loads(data) if len(data) == size else None


def _write(stream, message: dict) -> None:
    data = json.dumps(message).encode()
    stream.write(struct.pack("=I", len(data)) + data)
    stream.flush()


def _serve(client: socket.socket, number: int, answers: SimpleQueue) -> None:
    client.settimeout(3)
    with client.makefile("rb") as lines:
        order = json.loads(lines.readline(LIMIT))
    wait = min(max(float(order.pop("wait", 5)), 0.1), 30)
    _write(sys.stdout.buffer, {**order, "id": number})
    answer = {"error": "timeout"}
    try:
        while (found := answers.get(timeout=wait)).get("id") != number:
            pass  # Late, for an order nobody waits for.
        answer = found
    except Empty:
        pass
    client.sendall(json.dumps(answer).encode() + b"\n")


def main() -> None:
    place = folder()
    for path in (place.parent, place):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink() or path.stat().st_uid != os.getuid():
            raise SystemExit(1)
        path.chmod(0o700)
    address = place / f"{os.getpid()}.sock"
    address.unlink(missing_ok=True)
    answers: SimpleQueue = SimpleQueue()

    def leave(*_):
        address.unlink(missing_ok=True)
        os._exit(0)

    def listen():
        try:
            while (message := _read(sys.stdin.buffer)) is not None:
                if isinstance(message, dict):
                    answers.put(message)
        finally:
            leave()  # Chrome closed or the extension was removed.

    signal.signal(signal.SIGTERM, leave)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(address))
        address.chmod(0o600)
        server.listen(4)
        threading.Thread(target=listen, daemon=True).start()
        number = 0
        while True:
            client, _ = server.accept()
            number += 1
            with client:
                try:
                    _serve(client, number, answers)
                except (OSError, ValueError, TypeError, AttributeError):
                    continue


if __name__ == "__main__":
    main()
