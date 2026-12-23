from dataclasses import dataclass
import json
import os
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class Settings:
    provider: str = "ollama"
    model: str | None = None
    ollama_url: str = "http://127.0.0.1:11434"
    external_url: str | None = None
    external_model: str | None = None
    external_api_key: str | None = None
    runtime_dir: Path | None = None

    @property
    def socket_path(self) -> Path:
        if self.runtime_dir is None:
            raise RuntimeError("XDG_RUNTIME_DIR no está definido.")
        return self.runtime_dir / "kore" / "kored.sock"


def _config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "kore" / "config.toml"


def config_path() -> Path:
    return _config_path()


def default_endpoint(provider: str) -> str | None:
    return {
        "deepseek": "https://api.deepseek.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta",
        "gpt": "https://api.openai.com/v1",
        "grok": "https://api.x.ai/v1",
    }.get(provider)


def save_settings(settings: Settings) -> None:
    path = _config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    quote = json.dumps
    values = [f'provider = {quote(settings.provider)}']
    if settings.model:
        values.append(f'model = {quote(settings.model)}')
    if settings.ollama_url:
        values.append(f'ollama_url = {quote(settings.ollama_url)}')
    if settings.external_url:
        values.append(f'external_url = {quote(settings.external_url)}')
    if settings.external_model:
        values.append(f'external_model = {quote(settings.external_model)}')
    if settings.external_api_key:
        values.append(f'external_api_key = {quote(settings.external_api_key)}')
    path.write_text("\n".join(values) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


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
        provider=provider if provider in {"fake", "ollama", "deepseek", "gemini", "gpt", "grok"} else "ollama",
        model=str(model) if model else None,
        ollama_url=os.environ.get("KORE_OLLAMA_URL", str(data.get("ollama_url", "http://127.0.0.1:11434"))),
        external_url=os.environ.get("KORE_EXTERNAL_URL", data.get("external_url")) or default_endpoint(provider),
        external_model=os.environ.get("KORE_EXTERNAL_MODEL", data.get("external_model")) or None,
        external_api_key=os.environ.get("KORE_EXTERNAL_API_KEY", data.get("external_api_key")) or None,
        runtime_dir=Path(os.environ["XDG_RUNTIME_DIR"]) if os.environ.get("XDG_RUNTIME_DIR") else None,
    )

