import asyncio
import fcntl
import os
import signal
import socket
import stat

import uvicorn

from .api import create_app
from .config import load_settings
from .providers import FakeProvider, RoutedProvider
from .whatsapp_window import remove_leftovers


def terminate(_signal, _frame):
    # Uvicorn replays SIGTERM after shutdown. Unwind the socket cleanup too.
    raise SystemExit(0)


def main() -> None:
    settings = load_settings()
    socket_path = settings.socket_path
    socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(socket_path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(directory).st_uid != os.getuid():
            raise SystemExit("Directorio de Kore ajeno.")
        os.fchmod(directory, 0o700)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Kore ya está en ejecución.")
        if socket_path.is_symlink() or socket_path.exists():
            info = socket_path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                raise SystemExit("Ruta de socket no segura.")
            with socket.socket(socket.AF_UNIX) as probe:
                try:
                    probe.connect(str(socket_path))
                except ConnectionRefusedError:
                    socket_path.unlink()
                else:
                    raise SystemExit("Kore ya está en ejecución.")
        remove_leftovers()
        provider = RoutedProvider(FakeProvider(), None)
        provider.configure(settings)
        config = uvicorn.Config(create_app(provider), log_level="warning")
        signal.signal(signal.SIGTERM, terminate)
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(socket_path))
            identity = socket_path.lstat()
            try:
                socket_path.chmod(0o600)
                asyncio.run(uvicorn.Server(config).serve(sockets=[listener]))
            finally:
                if socket_path.exists() and os.path.samestat(identity, socket_path.lstat()):
                    socket_path.unlink()
    finally:
        os.close(directory)


if __name__ == "__main__":
    main()

