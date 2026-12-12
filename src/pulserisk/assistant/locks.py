"""In-process per-conversation serialization for assistant checkpoint writes."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from collections.abc import AsyncIterator


@dataclass
class _LockEntry:
    lock: asyncio.Lock
    users: int = 0


class ConversationLockRegistry:
    """Serialize turns sharing one checkpoint thread while isolating other threads."""

    def __init__(self) -> None:
        self._guard = asyncio.Lock()
        self._entries: dict[str, _LockEntry] = {}

    @asynccontextmanager
    async def hold(self, conversation_id: str) -> AsyncIterator[None]:
        async with self._guard:
            entry = self._entries.get(conversation_id)
            if entry is None:
                entry = _LockEntry(lock=asyncio.Lock())
                self._entries[conversation_id] = entry
            entry.users += 1

        acquired = False
        try:
            await entry.lock.acquire()
            acquired = True
            yield
        finally:
            if acquired:
                entry.lock.release()
            async with self._guard:
                entry.users -= 1
                if entry.users == 0:
                    self._entries.pop(conversation_id, None)

    @property
    def active_conversations(self) -> int:
        return len(self._entries)


conversation_run_locks = ConversationLockRegistry()
