from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, field_validator

from .desktop import SESSION_OVERRIDE_KEYS
from .policy import Capability, endpoint_allowed


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatRequest(StrictModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    message: str = Field(min_length=1, max_length=4000)
    # An edit resumes after the preceding reply. Empty means the first turn.
    resume_after: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{0,64}$")
    source: Literal["text", "voice"] = "text"
    desktop_session: dict[str, StrictStr] = Field(default_factory=dict, max_length=16)
    external_approved: StrictBool = False  # Legacy clients get a conflict, never permission.
    approval_id: str | None = Field(None, min_length=1, max_length=128)
    decision: Capability | Literal["cancel", "view_always"] | None = None
    # Both together answer a question with one of the options it offered.
    question_id: str | None = Field(None, min_length=1, max_length=128)
    answer: str | None = Field(None, min_length=1, max_length=255)
    stream: StrictBool = False  # Lines with the answer as it is written, and the usual response as the last one.

    @field_validator("desktop_session")
    @classmethod
    def validate_desktop_session(cls, value: dict[str, str]) -> dict[str, str]:
        if any(key not in SESSION_OVERRIDE_KEYS or len(item) > 2048
               or any(ord(char) < 32 or ord(char) == 127 for char in item)
               for key, item in value.items()):
            raise ValueError("Contexto de sesión gráfica no válido")
        return value


class ClearRequest(StrictModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class StopRequest(StrictModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class QuestionOption(StrictModel):
    id: str
    label: str


class Question(StrictModel):
    id: str
    options: list[QuestionOption]
    suggested: int  # The first options are likely matches.


class ChatResponse(StrictModel):
    ok: Literal[True] = True
    session_id: str
    request_id: str
    reply: str
    provider: Literal["fake", "deepseek", "gemini", "gpt", "grok", "external"]
    mode: Literal["natural"] = "natural"
    emotion: Literal["neutral", "happy", "surprised", "sad", "doubtful"]
    requires_approval: bool = False
    approval_reason: str | None = None
    approval_scope: str | None = None
    approval_id: str | None = None
    approval_kind: Capability | None = None
    approval_image: str | None = Field(None, repr=False)  # What would be sent.
    approval_lasting: bool = False  # Whether «view_always» is accepted.
    question: Question | None = None
    memories: list[int] = []  # Sent to the API with this message.
    consulted: list[Literal["reminders", "memories", "routines", "windows", "mail", "whatsapp", "web", "screen"]] = []  # Looked up by the API.
    speak_volume: float | None = None  # Set only when the panel should read the reply aloud.


class HealthResponse(StrictModel):
    ok: Literal[True] = True
    api_version: Literal[1] = 1
    provider: Literal["fake", "deepseek", "gemini", "gpt", "grok"]


class SpeechOutputSettings(StrictModel):
    enabled: StrictBool = False
    volume: float = Field(0.8, ge=0, le=1)
    read_private: StrictBool = False


class SpeechResponse(StrictModel):
    model: str
    endpoint: str
    api_key_set: bool
    output: SpeechOutputSettings = SpeechOutputSettings()


class SpeechUpdate(StrictModel):
    model: str = Field("", max_length=256)
    endpoint: str = Field("", max_length=2048)
    api_key: str = Field("", max_length=4096, repr=False)
    output: SpeechOutputSettings | None = None  # Older clients leave it unchanged.

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        endpoint = value.strip()
        if endpoint and not endpoint_allowed(endpoint):
            raise ValueError("Dirección de servicio no segura")
        return endpoint


class MailResponse(StrictModel):
    address: str = ""
    notify: bool = False
    rejected: bool = False


class MailUpdate(StrictModel):
    address: str = Field("", max_length=254)
    password: str = Field("", max_length=256, repr=False)
    notify: StrictBool = True
    disconnect: StrictBool = False


class WhatsAppResponse(StrictModel):
    state: str = "off"
    detail: str = ""
    linked: bool = False
    name: str = ""
    notify: bool = True
    voice: bool = False
    voice_error: str = ""  # Why it could not speak the last time.
    qr: str = Field("", repr=False)  # An image, only while linking.


class WhatsAppUpdate(StrictModel):
    action: Literal["link", "unlink", "notify", "hush"]
    notify: StrictBool = True
    voice: StrictBool | None = None  # Older clients leave it unchanged.


class WhatsAppChat(StrictModel):
    """A window on one chat. The token says which one."""
    token: str = Field(min_length=1, max_length=64)
    text: str | None = Field(None, max_length=4000)
    close: StrictBool = False


class WhatsAppMedia(StrictModel):
    token: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=128)


class RoomRequest(StrictModel):
    # Without these, only read.
    resting: StrictBool | None = None
    play: StrictStr | None = Field(default=None, max_length=300)  # The id of an installed game.


class InitiativeSettings(StrictModel):
    enabled: StrictBool
    games: StrictBool
    projects: StrictBool
    git: StrictBool
    breaks: StrictBool
    digest: StrictBool
    deadlines: StrictBool
    deadlines_api: StrictBool
    voice: StrictBool


class PersonalitySettings(StrictModel):
    tone: Literal["friendly", "direct", "formal"] = "friendly"
    length: Literal["normal", "short", "long"] = "normal"
    humor: Literal["normal", "none", "playful"] = "normal"
    name: str = Field("", max_length=200)
    character: Literal[
        "kore", "tsundere", "kuudere", "genki", "dandere", "chuunibyou", "ojou_sama", "senpai", "yandere", "butler",
        "ship_ai", "noir", "sage", "villain", "pirate", "bard", "gremlin", "hacker",
    ] = "kore"
    intensity: Literal["normal", "subtle", "intense"] = "normal"


class ToolSettings(StrictModel):
    reminders: StrictBool = False
    memories: StrictBool = False
    routines: StrictBool = False
    windows: StrictBool = False
    actions: StrictBool = False
    mail: StrictBool = False
    whatsapp: StrictBool = False
    web: StrictBool = False


class SettingsResponse(StrictModel):
    ok: Literal[True] = True
    provider: Literal["fake", "deepseek", "gemini", "gpt", "grok"]
    model: str | None = None
    endpoint: str | None = None
    api_key_set: bool = False
    advanced_provider: str | None = None
    advanced_model: str | None = None
    advanced_endpoint: str | None = None
    advanced_key_set: bool = False
    speech: SpeechResponse
    sudo_only: bool = False
    tools: ToolSettings = ToolSettings()
    mail: MailResponse = MailResponse()
    whatsapp: WhatsAppResponse = WhatsAppResponse()
    initiative: InitiativeSettings
    personality: PersonalitySettings = PersonalitySettings()


class PermissionsUpdate(StrictModel):
    sudo_only: StrictBool
    tools: ToolSettings | None = None  # Older clients leave it unchanged.


class ModelsRequest(StrictModel):
    provider: Literal["fake", "deepseek", "gemini", "gpt", "grok"]
    model: str | None = None
    endpoint: str | None = None
    api_key: str | None = None

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str | None) -> str | None:
        endpoint = (value or "").strip().rstrip("/")
        if endpoint and not endpoint_allowed(endpoint):
            raise ValueError("Dirección de servicio no segura")
        return endpoint or None


class SettingsUpdate(ModelsRequest):
    advanced_only: StrictBool = False


class ModelsResponse(StrictModel):
    ok: Literal[True] = True
    provider: Literal["fake", "deepseek", "gemini", "gpt", "grok"]
    models: list[str]


class ClearResponse(StrictModel):
    ok: Literal[True] = True
    session_id: str
    cleared: Literal[True] = True


class MemoriesRequest(StrictModel):
    action: Literal["list", "add", "edit", "delete", "delete_project", "delete_all", "share"]
    id: int | None = Field(None, ge=1)
    text: str = Field("", max_length=4000)
    project: str | None = Field(None, max_length=200)
    share: StrictBool | None = None


class Problem(StrictModel):
    path: str = Field(min_length=1, max_length=1000)  # Inside the project.
    line: int = Field(ge=1)
    severity: Literal["error", "warning", "info", "hint"]
    message: str = Field(min_length=1, max_length=2000)
    source: str = Field("", max_length=100)
    code: str = Field("", max_length=200)  # The text of that line.


class ProblemsRequest(StrictModel):
    project: str = Field(min_length=1, max_length=4000)
    problems: list[Problem] = Field(min_length=1, max_length=20)


class TasksRequest(StrictModel):
    action: Literal["list", "review", "accept", "stop", "remove", "test", "stop_test"]
    id: int | None = Field(None, ge=1)
    digest: str = Field("", max_length=64)
    command: str = Field("", max_length=4000)


class ScreenRequest(StrictModel):
    """The programs Kore may look at without asking."""
    action: Literal["list", "revoke"]
    program: str = Field("", max_length=255)


class ModeRow(StrictModel):
    """A step as the editor of the panel shows it."""
    kind: Literal["open", "site", "close", "control"]
    app: str | None = Field(None, max_length=255)
    apps: list[str] = Field([], max_length=8)
    every: StrictBool = True
    label: str | None = Field(None, max_length=250)
    url: str | None = Field(None, max_length=2000)
    account: str | None = Field(None, max_length=80)
    workspace: int | None = Field(None, ge=1, le=999)
    monitor: str | None = Field(None, max_length=48)
    operation: str | None = Field(None, max_length=40)
    value: int | None = Field(None, ge=0, le=100)
    name: str | None = Field(None, max_length=64)


class ModesRequest(StrictModel):
    action: Literal["list", "save", "remove"]
    name: str = Field("", max_length=40)
    replaces: str = Field("", max_length=40)
    steps: list[ModeRow] = Field([], max_length=24)


class ChatEntry(StrictModel):
    turn_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    question: str = Field(min_length=1, max_length=4000)
    answer: str
    edited: bool = False


class ChatsRequest(StrictModel):
    action: Literal["list", "create", "open", "delete", "dismiss"]
    chat_id: str | None = Field(None, pattern=r"^saved-[a-f0-9]{32}$")
    title: str = Field("", max_length=80)
    source_id: str | None = Field(None, pattern=r"^panel-[A-Za-z0-9_-]{1,58}$")
    entries: list[ChatEntry] = Field(default_factory=list)
