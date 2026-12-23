from dataclasses import dataclass, field
import asyncio
from collections import OrderedDict
from typing import Any

from .providers import ProviderError


@dataclass
class Session:
    turns: list[dict[str, str]] = field(default_factory=list)
    results: dict[str, tuple[str, str, str, str]] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ConversationStore:
    def __init__(self, provider: Any):
        self.provider = provider
        self.sessions: OrderedDict[str, Session] = OrderedDict()

    def _session(self, session_id: str) -> Session:
        session = self.sessions.setdefault(session_id, Session())
        self.sessions.move_to_end(session_id)
        while len(self.sessions) > 32:
            self.sessions.popitem(last=False)
        return session

    async def chat(self, session_id: str, request_id: str, message: str, external_approved: bool = False) -> tuple[str, str, str]:
        session = self._session(session_id)
        if request_id in session.results:
            old_message, reply, emotion, source = session.results[request_id]
            if old_message != message:
                raise ProviderError("request_conflict", "El request_id ya se usó con otro mensaje.")
            return reply, emotion, source
        if session.lock.locked():
            raise ProviderError("busy", "La sesión ya está procesando una solicitud.")
        async with session.lock:
            if request_id in session.results:
                old_message, reply, emotion, source = session.results[request_id]
                if old_message != message:
                    raise ProviderError("request_conflict", "El request_id ya se usó con otro mensaje.")
                return reply, emotion, source
            result = await self.provider.complete(
                [*session.turns, {"role": "user", "content": message}],
                external_approved=external_approved,
            ) if external_approved else await self.provider.complete(
                [*session.turns, {"role": "user", "content": message}]
            )
            if len(result) == 2:
                reply, emotion = result
                source = self.provider.name
            else:
                reply, emotion, source = result
            session.turns.extend(({"role": "user", "content": message}, {"role": "assistant", "content": reply}))
            session.turns = session.turns[-20:]
            session.results[request_id] = (message, reply, emotion, source)
            return reply, emotion, source

    def clear(self, session_id: str) -> None:
        self.sessions.pop(session_id, None)

