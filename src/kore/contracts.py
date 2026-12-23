from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatRequest(StrictModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    message: str = Field(min_length=1, max_length=4000)
    external_approved: bool = False


class ClearRequest(StrictModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class ChatResponse(StrictModel):
    ok: Literal[True] = True
    session_id: str
    request_id: str
    reply: str
    provider: Literal["fake", "ollama", "deepseek", "gemini", "gpt", "grok", "external"]
    mode: Literal["natural"] = "natural"
    emotion: Literal["neutral", "happy"]
    requires_approval: bool = False
    approval_reason: str | None = None
    approval_scope: str | None = None


class HealthResponse(StrictModel):
    ok: Literal[True] = True
    api_version: Literal[1] = 1
    provider: Literal["fake", "ollama", "deepseek", "gemini", "gpt", "grok"]


class SettingsResponse(StrictModel):
    provider: Literal["fake", "ollama", "deepseek", "gemini", "gpt", "grok"]
    model: str | None = None
    endpoint: str | None = None
    api_key_set: bool = False


class SettingsUpdate(StrictModel):
    provider: Literal["fake", "ollama", "deepseek", "gemini", "gpt", "grok"]
    model: str | None = None
    endpoint: str | None = None
    api_key: str | None = None


class ClearResponse(StrictModel):
    ok: Literal[True] = True
    session_id: str
    cleared: Literal[True] = True

