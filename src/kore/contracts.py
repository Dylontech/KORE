from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatRequest(StrictModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    message: str = Field(min_length=1, max_length=4000)


class ClearRequest(StrictModel):
    session_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


class ChatResponse(StrictModel):
    ok: Literal[True] = True
    session_id: str
    request_id: str
    reply: str
    provider: Literal["fake", "ollama"]
    mode: Literal["natural"] = "natural"
    emotion: Literal["neutral", "happy"]


class HealthResponse(StrictModel):
    ok: Literal[True] = True
    api_version: Literal[1] = 1
    provider: Literal["fake", "ollama"]


class ClearResponse(StrictModel):
    ok: Literal[True] = True
    session_id: str
    cleared: Literal[True] = True

