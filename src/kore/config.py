from dataclasses import dataclass
import os
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class Settings:
    provider: str = "ollama"
    model: str | None = None
    ollama_url: str = "http://127.0.0.1:11434"
    runtime_dir: Path | None = None

    @property
    def socket_path(self) -> Path:
        if self.runtime_dir is None:
            raise RuntimeError("XDG_RUNTIME_DIR no está definido.")
        return self.runtime_dir / "kore" / "kored.sock"


def _config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "kore" / "config.toml"


def load_settings() -> Settings:
    data: dict[str, object] = {}
    path = _config_path()
    if path.is_file():
        with path.open("rb") as stream:
            loaded = tomllib.load(stream)
        data.update(loaded)
    provider = os.environ.get("KORE_PROVIDER", str(data.get("provider", "ollama"))).lower()
    model = os.environ.get("KORE_MODEL", data.get("model"))
    return Settings(
        provider=provider if provider in {"fake", "ollama"} else "ollama",
        model=str(model) if model else None,
        ollama_url=os.environ.get("KORE_OLLAMA_URL", str(data.get("ollama_url", "http://127.0.0.1:11434"))),
        runtime_dir=Path(os.environ["XDG_RUNTIME_DIR"]) if os.environ.get("XDG_RUNTIME_DIR") else None,
    )

