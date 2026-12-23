from collections.abc import Sequence
import re
import httpx


SYSTEM_PROMPT = (
    "Eres Kore, una compañera de escritorio adulta, amigable y curiosa. "
    "Habla en español de México, con naturalidad y precisión. Responde a la petición "
    "y pregunta solo si hace falta. Puedes discrepar con respeto. En esta versión solo "
    "conversas por texto. No puedes ver la pantalla, ejecutar cambios, buscar en internet "
    "ni recordar otras sesiones. No afirmes haber realizado acciones."
)


def _visible_reply(content: str) -> str:
    """Remove Qwen reasoning blocks if the provider returns them in content."""
    if "</think>" in content:
        content = content.rsplit("</think>", 1)[1]
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL | re.IGNORECASE)
    return content.strip()


class ProviderError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class FakeProvider:
    name = "fake"

    async def complete(self, turns: Sequence[dict[str, str]]) -> tuple[str, str]:
        message = turns[-1]["content"]
        if message == "Hola, Kore":
            return "¡Hola! ¿En qué trabajamos hoy?", "happy"
        return f"Prueba local: {message}", "neutral"


class OllamaProvider:
    name = "ollama"

    def __init__(self, url: str, model: str | None):
        self.url = url.rstrip("/")
        self.model = model

    async def complete(self, turns: Sequence[dict[str, str]]) -> tuple[str, str]:
        if not self.model:
            raise ProviderError("model_missing", "No hay un modelo de Ollama configurado.")
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, *turns]
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    f"{self.url}/api/chat",
                    json={"model": self.model, "messages": messages, "stream": False, "think": False},
                )
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "Ollama tardó demasiado en responder.") from exc
        except httpx.ConnectError as exc:
            raise ProviderError("provider_unavailable", "Ollama no está disponible.") from exc
        if response.status_code == 404:
            raise ProviderError("model_missing", "El modelo de Ollama no está disponible.")
        if response.status_code >= 400:
            raise ProviderError("provider_unavailable", "Ollama rechazó la solicitud.")
        try:
            content = response.json()["message"]["content"]
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("invalid_response", "Ollama devolvió una respuesta inválida.") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("invalid_response", "Ollama devolvió una respuesta vacía.")
        content = _visible_reply(content)
        if not content:
            raise ProviderError("invalid_response", "Ollama devolvió una respuesta sin texto visible.")
        return content, "neutral"

