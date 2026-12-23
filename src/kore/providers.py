from collections.abc import Sequence
import re
from typing import Any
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


class ExternalApprovalRequired(Exception):
    """The request is operational and needs explicit consent before leaving the device."""

    def __init__(self, reason: str, scope: str):
        super().__init__(reason)
        self.reason = reason
        self.scope = scope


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
                    json={
                        "model": self.model,
                        "messages": messages,
                        "stream": False,
                        "think": False,
                        "options": {"num_ctx": 8192, "num_predict": 2048},
                    },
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


EXTERNAL_SYSTEM_PROMPT = (
    "Eres Kore en modo de planificación avanzada. Analiza la tarea del usuario y devuelve "
    "un plan seguro, concreto y verificable. No ejecutes comandos, no afirmes haber creado "
    "archivos, no abras aplicaciones y no inventes resultados. Señala los archivos, cambios, "
    "pruebas y permisos que necesitaría una ejecución posterior. Responde en español de México."
)


class ExternalProvider:
    name = "external"

    def __init__(self, url: str, model: str | None, api_key: str | None, provider: str = "external"):
        self.url = url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.name = provider

    async def complete(self, turns: Sequence[dict[str, str]]) -> tuple[str, str]:
        if not self.model:
            raise ProviderError("external_not_configured", "No hay un modelo de API externa configurado.")
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                if self.name == "gemini":
                    response = await client.post(
                        f"{self.url}/models/{self.model}:generateContent",
                        params={"key": self.api_key} if self.api_key else None,
                        json={
                            "systemInstruction": {"parts": [{"text": EXTERNAL_SYSTEM_PROMPT}]},
                            "contents": [{"role": "user", "parts": [{"text": t["content"]}]} for t in turns],
                        },
                    )
                else:
                    response = await client.post(
                        f"{self.url}/chat/completions",
                        headers=headers,
                        json={
                            "model": self.model,
                            "messages": [{"role": "system", "content": EXTERNAL_SYSTEM_PROMPT}, *turns],
                            "stream": False,
                        },
                    )
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "La API externa tardó demasiado en responder.") from exc
        except httpx.ConnectError as exc:
            raise ProviderError("provider_unavailable", "La API externa no está disponible.") from exc
        if response.status_code in {401, 403}:
            raise ProviderError("external_auth", "La API externa rechazó la autenticación.")
        if response.status_code == 404:
            raise ProviderError("model_missing", "El modelo de la API externa no está disponible.")
        if response.status_code >= 400:
            raise ProviderError("provider_unavailable", "La API externa rechazó la solicitud.")
        try:
            payload = response.json()
            if self.name == "gemini":
                content = payload["candidates"][0]["content"]["parts"][0]["text"]
            else:
                content = payload["choices"][0]["message"]["content"]
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise ProviderError("invalid_response", "La API externa devolvió una respuesta inválida.") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("invalid_response", "La API externa devolvió una respuesta vacía.")
        content = _visible_reply(content)
        if not content:
            raise ProviderError("invalid_response", "La API externa devolvió una respuesta sin texto visible.")
        return content, "neutral"


_OPERATIONAL_REQUEST = re.compile(
    r"\b(?:modifica|modificar|crea|crear|escribe|escribir|archivo|sistema|ejecuta|ejecutar|"
    r"instala|interactúa|interactuar|abre|abrir|lanza|lanzar|codex|vscode|vs code)\b",
    re.IGNORECASE,
)


class RoutedProvider:
    """Keep ordinary conversation local and gate operational requests before external use."""

    def __init__(self, local: Any, external: ExternalProvider | None, settings=None):
        self.local = local
        self.external = external
        self.settings = settings

    @property
    def name(self):
        return self.local.name

    def configure(self, settings):
        self.settings = settings
        if settings.provider == "fake":
            self.local = FakeProvider()
            self.external = None
        elif settings.provider == "ollama":
            self.local = OllamaProvider(settings.ollama_url, settings.model)
            self.external = None
        else:
            self.local = ExternalProvider(
                settings.external_url or "",
                settings.external_model or settings.model,
                settings.external_api_key,
                settings.provider,
            )
            self.external = self.local

    async def complete(self, turns: Sequence[dict[str, str]], external_approved: bool = False):
        message = turns[-1]["content"]
        if not _OPERATIONAL_REQUEST.search(message):
            reply, emotion = await self.local.complete(turns)
            return reply, emotion, self.local.name
        if self.external is None:
            raise ProviderError("external_not_configured", "La API externa no está configurada para tareas operativas.")
        if not external_approved:
            raise ExternalApprovalRequired(
                "La solicitud parece requerir cambios o interacción con aplicaciones.",
                "Se enviará a la API externa el mensaje actual y el contexto de esta sesión para elaborar un plan.",
            )
        reply, emotion = await self.external.complete(turns)
        return reply, emotion, self.external.name

