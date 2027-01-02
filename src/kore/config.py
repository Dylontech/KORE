import json
import os
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

from .policy import endpoint_allowed

API_TIMEOUT = 120
TASK_TIMEOUT = 300  # A task of several steps, between two approvals.
CHAT_BRIDGE_TIMEOUT = TASK_TIMEOUT + 5
PROVIDERS = {"fake", "deepseek", "gemini", "gpt", "grok"}


@dataclass(frozen=True)
class SpeechSettings:
    endpoint: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)

    @classmethod
    def from_environment(cls):
        # Legacy installations use these until the first explicit save in Voz.
        url = os.getenv("KORE_STT_URL", "").strip()
        model = os.getenv("KORE_STT_MODEL", "").strip()
        if not model or not endpoint_allowed(url):
            return cls()
        return cls(url, model, os.getenv("KORE_STT_API_KEY", "").strip())

    def matches(self, endpoint: str, model: str) -> bool:
        return self.endpoint == endpoint and self.model == model


@dataclass(frozen=True)
class Settings:
    provider: str = "deepseek"
    model: str | None = None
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
    if not provider or provider == "fake" or not model:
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
    quote = json.dumps
    values = [f'provider = {quote(settings.provider)}']
    if settings.model:
        values.append(f'model = {quote(settings.model)}')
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
    write_private(path, "\n".join(values) + "\n")


def write_private(path: Path, content: str) -> None:
    # The temporary file is private from creation and lives on the same filesystem.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("Ruta de configuración no segura.")
    temporary = None
    try:
        with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_speech_settings(speech: SpeechSettings) -> None:
    # A voice-only save must never persist chat overrides from the environment.
    values = [f"endpoint = {json.dumps(speech.endpoint)}", f"model = {json.dumps(speech.model)}"]
    if speech.api_key:
        values.append(f"api_key = {json.dumps(speech.api_key)}")
    write_private(config_path().with_name("speech.toml"), "\n".join(values) + "\n")


def load_speech_settings() -> SpeechSettings | None:
    path = config_path().with_name("speech.toml")
    try:
        with path.open("rb") as stream:
            saved = tomllib.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return SpeechSettings()
    endpoint, model, key = (saved.get(k, "") for k in ("endpoint", "model", "api_key"))
    if not all(isinstance(v, str) for v in (endpoint, model, key)):
        return SpeechSettings()
    if endpoint and not endpoint_allowed(endpoint):
        return SpeechSettings()
    return SpeechSettings(endpoint, model, key)


@dataclass(frozen=True)
class SpeechOutput:
    enabled: bool = False
    volume: float = 0.8
    read_private: bool = False


def save_speech_output(output: SpeechOutput) -> None:
    write_private(config_path().with_name("tts.toml"),
                  f"enabled = {json.dumps(output.enabled)}\nvolume = {output.volume}\n"
                  f"read_private = {json.dumps(output.read_private)}\n")


def load_speech_output() -> SpeechOutput:
    """Silent by default. Anything unreadable stays silent."""
    try:
        with config_path().with_name("tts.toml").open("rb") as stream:
            saved = tomllib.load(stream)
        volume = float(saved["volume"])
        if not 0 <= volume <= 1:
            return SpeechOutput()
        return SpeechOutput(saved["enabled"] is True, volume, saved["read_private"] is True)
    except (OSError, ValueError, KeyError, TypeError):
        return SpeechOutput()


@dataclass(frozen=True)
class Suggestions:
    """What Kore may bring up by itself. Nothing until the user turns it on."""
    enabled: bool = False
    games: bool = True
    projects: bool = True
    git: bool = True
    breaks: bool = True
    digest: bool = True
    deadlines: bool = True
    deadlines_api: bool = True
    voice: bool = True


def save_suggestions(suggestions: Suggestions) -> None:
    write_private(config_path().with_name("initiative.toml"),
                  "".join(f"{key} = {json.dumps(value)}\n" for key, value in asdict(suggestions).items()))


def load_suggestions() -> Suggestions:
    try:
        with config_path().with_name("initiative.toml").open("rb") as stream:
            saved = tomllib.load(stream)
    except (OSError, ValueError):
        return Suggestions()
    # Anything but an explicit true stays off.
    return Suggestions(**{key: saved.get(key) is True for key in asdict(Suggestions())})


def save_permissions(sudo_only: bool) -> None:
    write_private(config_path().with_name("permissions.toml"),
                  f"sudo_only = {'true' if sudo_only else 'false'}\n")


def load_permissions() -> bool:
    """True skips approvals except for sudo. Anything unreadable keeps asking."""
    try:
        with config_path().with_name("permissions.toml").open("rb") as stream:
            return tomllib.load(stream).get("sudo_only") is True
    except (OSError, ValueError):
        return False


@dataclass(frozen=True)
class ToolSources:
    """What the chat API may look up by itself, and whether it may chain actions. Nothing until the user turns it on."""
    reminders: bool = False
    memories: bool = False
    routines: bool = False
    windows: bool = False
    actions: bool = False
    mail: bool = False
    whatsapp: bool = False
    web: bool = False


def save_tool_sources(sources: ToolSources) -> None:
    write_private(config_path().with_name("tools.toml"),
                  "".join(f"{key} = {json.dumps(value)}\n" for key, value in asdict(sources).items()))


def load_tool_sources() -> ToolSources:
    try:
        with config_path().with_name("tools.toml").open("rb") as stream:
            saved = tomllib.load(stream)
    except (OSError, ValueError):
        return ToolSources()
    # Anything but an explicit true stays off.
    return ToolSources(**{key: saved.get(key) is True for key in asdict(ToolSources())})


def save_memory_sharing(share: bool) -> None:
    write_private(config_path().with_name("memory.toml"), f"share = {json.dumps(share)}\n")


def load_memory_sharing() -> bool:
    """Whether related memories go with a chat message. A damaged file sends nothing."""
    try:
        with config_path().with_name("memory.toml").open("rb") as stream:
            return tomllib.load(stream).get("share") is True
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False


def load_settings() -> Settings:
    data: dict[str, object] = {}
    path = _config_path()
    if path.is_file():
        with path.open("rb") as stream:
            loaded = tomllib.load(stream)
        data.update(loaded)
    provider = os.environ.get("KORE_PROVIDER", str(data.get("provider", "deepseek"))).lower()
    if provider not in PROVIDERS:
        # Configurations from versions with other providers continue on their saved API.
        provider = data.get("advanced_provider")
        if provider not in PROVIDERS:
            provider = "deepseek"
        data.pop("model", None)
        data.update(external_url=data.get("advanced_url"), external_model=data.get("advanced_model"))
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
    return Settings(
        provider=provider,
        model=str(model) if model else None,
        external_url=external_url,
        external_model=external_model,
        external_api_key=legacy_api_key,
        advanced_provider=data.get("advanced_provider"),
        advanced_model=data.get("advanced_model"),
        advanced_url=data.get("advanced_url"),
        api_keys=api_keys,
        runtime_dir=Path(os.environ["XDG_RUNTIME_DIR"]) if os.environ.get("XDG_RUNTIME_DIR") else None,
    )

