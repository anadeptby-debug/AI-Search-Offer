"""Чтение Telegram через свой аккаунт (Telethon): каналы, группы и чаты, в том числе
без подписки — история публичных чатов читается и так.

Подход «опрашивать историю вместо подписки на события» взят из tg-lead-radar
(MIT, © 2026 David Tirayan): так аккаунт не обрастает подписками, а публичные
группы видны, чего не умеет веб-превью.

Аккаунт ничего не пишет и используется только для групп и закрытых чатов (см. telegram_hybrid.py).
"""

import asyncio
import logging

from telethon import TelegramClient
from telethon.errors import FloodWaitError

from .base import Post

log = logging.getLogger(__name__)

FETCH_LIMIT = 40


class TelegramUserCollector:
    kind = "telegram"

    def __init__(self, client: TelegramClient):
        self.client = client
        self._entities: dict[str, object] = {}

    async def _entity(self, address: str):
        if address not in self._entities:
            self._entities[address] = await self.client.get_entity(address.lstrip("@"))
        return self._entities[address]

    async def fetch(self, address: str, state: dict) -> list[Post]:
        try:
            entity = await self._entity(address)
            last = int(state.get("last_id", 0))
            messages = await self.client.get_messages(entity, limit=FETCH_LIMIT, min_id=last)
        except FloodWaitError as exc:
            log.warning("FloodWait %ss на %s — ждём", exc.seconds, address)
            await asyncio.sleep(exc.seconds + 1)
            return []
        username = getattr(entity, "username", None)
        state["megagroup"] = bool(getattr(entity, "megagroup", False))
        posts = []
        for m in sorted(messages, key=lambda x: x.id):
            state["last_id"] = max(int(state.get("last_id", 0)), m.id)
            text = getattr(m, "message", None)
            if not text:
                continue
            if username:
                url = f"https://t.me/{username}/{m.id}"
            else:
                url = f"https://t.me/c/{str(entity.id).removeprefix('-100')}/{m.id}"
            sender = getattr(m, "sender", None)
            posts.append(
                Post(
                    external_id=str(m.id),
                    text=text,
                    url=url,
                    author=(getattr(sender, "username", None) or "") if sender else "",
                    published_at=m.date,
                )
            )
        return posts


def make_client(session_path: str, api_id: int, api_hash: str) -> TelegramClient:
    return TelegramClient(session_path, api_id, api_hash)
