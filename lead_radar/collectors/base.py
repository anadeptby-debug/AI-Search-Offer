from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

import httpx

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) lead-radar/0.1"


@dataclass
class Post:
    """То, что сборщик отдаёт конвейеру. Один формат для всех источников."""

    external_id: str
    text: str
    url: str = ""
    title: str = ""
    author: str = ""
    published_at: datetime | None = None
    # Что источник знает сам (бюджет с биржи, категория и т.п.) — подсказка конвейеру
    extra: dict = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        if self.title and not self.text.startswith(self.title):
            return f"{self.title}\n{self.text}".strip()
        return self.text.strip()


class Collector(Protocol):
    kind: str

    async def fetch(self, address: str, state: dict) -> list[Post]:
        """Новые посты источника. state — курсор, сборщик может его менять."""
        ...


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=30,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "ru-RU,ru;q=0.9"},
    )
