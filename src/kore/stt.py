"""Optional audio transcription: one short PCM utterance, no chat context."""
import asyncio
import io
import wave
from dataclasses import dataclass, field

import httpx

from .config import SpeechSettings
from .policy import endpoint_allowed
from .providers import ProviderError

SAMPLE_RATE = 16_000
MAX_BYTES = SAMPLE_RATE * 2 * 15
TIMEOUT = 8
DEEPSEEK_ASR_ENDPOINT = "https://api.deepseek.com/v1/tools/asr"


@dataclass(frozen=True)
class SpeechAPI:
    url: str
    model: str
    key: str = field(repr=False)

    @classmethod
    def configured(cls, settings: SpeechSettings):
        deepseek = settings.endpoint.rstrip("/") == DEEPSEEK_ASR_ENDPOINT
        if (settings.mode == "local" or (not settings.model and not deepseek)
                or not endpoint_allowed(settings.endpoint)):
            return None
        return cls(settings.endpoint, settings.model, settings.api_key)

    async def transcribe(self, pcm: bytes) -> str:
        if not pcm or len(pcm) > MAX_BYTES or len(pcm) % 2:
            raise ProviderError("invalid_request", "Audio de dictado no válido.")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(SAMPLE_RATE)
            audio.writeframes(pcm)
        headers = {"authorization": f"Bearer {self.key}"} if self.key else {}
        deepseek = self.url.rstrip("/") == DEEPSEEK_ASR_ENDPOINT
        data = {} if deepseek else {"model": self.model, "language": "es"}
        try:
            async with asyncio.timeout(TIMEOUT), httpx.AsyncClient(timeout=TIMEOUT) as client:
                response = await client.post(
                    self.url, headers=headers, data=data,
                    files={"file": ("dictado.wav", buffer.getvalue(), "audio/wav")},
                )
                if response.status_code in (401, 403):
                    raise ProviderError("external_auth", "La API de voz rechazó la clave.")
                response.raise_for_status()
                text = response.json()["text"]
        except (TimeoutError, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise ProviderError("provider_unavailable", "Falló la transcripción remota.") from exc
        if not isinstance(text, str) or not 0 < len(text.strip()) <= 2000:
            raise ProviderError("invalid_response", "Transcripción de audio no válida.")
        return text.strip()
