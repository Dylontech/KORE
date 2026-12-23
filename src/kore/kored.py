import asyncio
import os
from pathlib import Path

import uvicorn

from .api import create_app
from .config import load_settings
from .providers import FakeProvider, OllamaProvider


def main() -> None:
    settings = load_settings()
    socket_path = settings.socket_path
    socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(socket_path.parent, 0o700)
    if socket_path.exists():
        socket_path.unlink()
    provider = FakeProvider() if settings.provider == "fake" else OllamaProvider(settings.ollama_url, settings.model)
    config = uvicorn.Config(create_app(provider), uds=str(socket_path), log_level="warning")
    asyncio.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()

