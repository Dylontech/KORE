import asyncio
import os
from pathlib import Path

import uvicorn

from .api import create_app
from .config import load_settings
from .providers import FakeProvider, RoutedProvider


def main() -> None:
    settings = load_settings()
    socket_path = settings.socket_path
    socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(socket_path.parent, 0o700)
    if socket_path.exists():
        socket_path.unlink()
    provider = RoutedProvider(FakeProvider(), None)
    provider.configure(settings)
    config = uvicorn.Config(create_app(provider), uds=str(socket_path), log_level="warning")
    asyncio.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()

