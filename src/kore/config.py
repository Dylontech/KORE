from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import tomllib

OLLAMA_TIMEOUT = 180
API_TIMEOUT = 120
CHAT_BRIDGE_TIMEOUT = max(OLLAMA_TIMEOUT, API_TIMEOUT) + 5


@dataclass(frozen=True)
class Settings:
    provider: str = "ollama"
    model: str | None = None
    ollama_url: str = "http://127.0.0.1:11434"
    external_url: str | None = None
    external_model: str | None = None
    external_api_key: str | None = None
    advanced_provider: str | None = None
    advanced_model: str | None = None
    advanced_url: str | None = None
    api_keys: dict[str, str] = field(default_factory=dict)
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


def default_endpoint(provider: str | None) -> str | None:
    return {
        "deepseek": "https://api.deepseek.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta",
        "gpt": "https://api.openai.com/v1",
        "grok": "https://api.x.ai/v1",
    }.get(provider)


def credential_key(provider: str | None, model: str | None, endpoint: str | None = None) -> str | None:
    if not provider or provider in {"fake", "ollama"} or not model:
        return None
    if endpoint and endpoint.rstrip("/") != default_endpoint(provider):
        return json.dumps([provider, model, endpoint.rstrip("/")])
    return f"{provider}:{model}"


def api_key_for(settings: Settings, provider: str, model: str | None) -> str | None:
    endpoint = settings.external_url if provider == settings.provider else None
    key = credential_key(provider, model, endpoint)
    return settings.api_keys.get(key) if key is not None else None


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
    if settings.advanced_provider and settings.advanced_model and settings.advanced_url:
        values.extend([
            f'advanced_provider = {quote(settings.advanced_provider)}',
            f'advanced_model = {quote(settings.advanced_model)}',
            f'advanced_url = {quote(settings.advanced_url)}',
        ])
    if settings.api_keys:
        values.append("")
        values.append("[api_keys]")
        values.extend(f'{quote(key)} = {quote(value)}' for key, value in sorted(settings.api_keys.items()))
    # The temporary file is private from creation and lives on the same filesystem.
    stream = NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write("\n".join(values) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def load_settings() -> Settings:
    data: dict[str, object] = {}
    path = _config_path()
    if path.is_file():
        with path.open("rb") as stream:
            loaded = tomllib.load(stream)
        data.update(loaded)
    provider = os.environ.get("KORE_PROVIDER", str(data.get("provider", "ollama"))).lower()
    model = os.environ.get("KORE_MODEL", data.get("model"))
    legacy_api_key = os.environ.get("KORE_EXTERNAL_API_KEY", data.get("external_api_key")) or None
    configured_keys = data.get("api_keys", {})
    api_keys = {}
    if isinstance(configured_keys, dict):
        api_keys = {
            str(key): str(value)
            for key, value in configured_keys.items()
            if isinstance(key, str) and isinstance(value, str)
        }
    external_model = os.environ.get("KORE_EXTERNAL_MODEL", data.get("external_model")) or None
    external_url = os.environ.get("KORE_EXTERNAL_URL", data.get("external_url")) or default_endpoint(provider)
    current_key = credential_key(provider, external_model or model, external_url)
    if legacy_api_key and current_key and current_key not in api_keys:
        api_keys[current_key] = legacy_api_key
    # Older configs retained the last API's URL/model when returning to Ollama.
    if provider == "ollama" and not data.get("advanced_provider") and external_url and external_model:
        for name in ("deepseek", "gemini", "gpt", "grok"):
            key = credential_key(name, external_model, external_url)
            if external_url.rstrip("/") == default_endpoint(name) and key in api_keys:
                data.update(advanced_provider=name, advanced_model=external_model, advanced_url=external_url)
                break
    return Settings(
        provider=provider if provider in {"fake", "ollama", "deepseek", "gemini", "gpt", "grok"} else "ollama",
        model=str(model) if model else None,
        ollama_url=os.environ.get("KORE_OLLAMA_URL", str(data.get("ollama_url", "http://127.0.0.1:11434"))),
        external_url=external_url,
        external_model=external_model,
        external_api_key=legacy_api_key,
        advanced_provider=data.get("advanced_provider"),
        advanced_model=data.get("advanced_model"),
        advanced_url=data.get("advanced_url"),
        api_keys=api_keys,
        runtime_dir=Path(os.environ["XDG_RUNTIME_DIR"]) if os.environ.get("XDG_RUNTIME_DIR") else None,
    )

