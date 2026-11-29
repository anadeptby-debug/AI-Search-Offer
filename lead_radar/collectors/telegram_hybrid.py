"""Telegram через один аккаунт с минимальной нагрузкой на него.

Аккаунт один — и для чтения, и для откликов, поэтому его берегут:
- открытые каналы читаются через веб-превью t.me/s/… вообще без аккаунта;
- аккаунт нужен только там, где превью нет: группы, чаты, закрытые каналы;
- такие источники опрашиваются аккаунтом не чаще, чем раз в `account_interval` секунд.

Какой путь у источника, решается один раз и запоминается в его состоянии (`via`).
"""

import time

from .base import Post


class HybridTelegramCollector:
    kind = "telegram"

    def __init__(self, web, account=None, account_interval: int = 300):
        self.web = web
        self.account = account
        self.account_interval = account_interval

    async def fetch(self, address: str, state: dict) -> list[Post]:
        if state.get("via") != "account":
            posts = await self.web.fetch(address, state)
            if posts or state.get("last_id"):
                # Превью есть (в нём нашёлся хотя бы один пост) — читаем без аккаунта
                state["via"] = "web"
                return posts
            if self.account is None:
                return []
            state["via"] = "account"  # превью пустое: группа или закрытый канал
        if self.account is None:
            return []
        now = time.time()
        if now < float(state.get("account_next", 0)):
            return []
        state["account_next"] = now + self.account_interval
        return await self.account.fetch(address, state)
