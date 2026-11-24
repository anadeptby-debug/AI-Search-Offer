"""Поиск новых Telegram-источников.

Идеи — из nexio-freelance-bot (обход упоминаний в уже известных каналах, проверка числа
подписчиков через t.me/s, глобальный поиск через аккаунт) и telegram-agent (поиск чатов
по темам через contacts.SearchRequest, очередь «найдено → одобрено»). Код свой.

Кандидат оценивается по последним постам: какая доля проходит наш фильтр по словам,
как давно был последний пост, сколько подписчиков. Подходящие попадают в панель со
статусом «кандидат» — подключает их человек.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import select

from .collectors.base import Post
from .collectors.telegram_web import parse_preview
from .db import SOURCE_CANDIDATE, SOURCE_REJECTED, Source
from .pipeline.prefilter import _VETO, WEAK_CATEGORIES, match

log = logging.getLogger(__name__)

# Темы для поиска через аккаунт Telegram
SEARCH_QUERIES = [
    "фриланс заказы", "заказы разработка", "заказы программистам", "ищу разработчика",
    "заказы телеграм бот", "заказы сайты", "фриланс it", "удаленная работа it проекты",
    "заказы n8n", "заказы нейросети", "бизнес чат предприниматели", "предприниматели беларусь",
    "бизнес клуб минск", "предприниматели москва", "владельцы бизнеса чат", "маркетплейсы селлеры чат",
]

_MENTION = re.compile(r"(?:https?://)?t\.me/(?!s/|c/|joinchat|\+)([A-Za-z][A-Za-z0-9_]{3,31})|@([A-Za-z][A-Za-z0-9_]{3,31})")
_COUNTER = re.compile(r'<span class="counter_value">([^<]+)</span>\s*<span class="counter_type">(subscribers|members)</span>')
_TITLE = re.compile(r'<div class="tgme_channel_info_header_title"><span[^>]*>(.*?)</span>', re.S)
# Явный мусор среди упоминаний: боты, сервисные аккаунты
_SKIP_SUFFIX = ("bot", "_bot", "support", "admin", "manager")

MIN_POSTS = 5
MIN_LEAD_SHARE = 0.2
MAX_SILENCE_DAYS = 14
MIN_SUBSCRIBERS = 300


@dataclass
class Evaluation:
    username: str
    title: str = ""
    subscribers: int = 0
    posts: int = 0
    lead_share: float = 0.0
    days_silent: float | None = None

    @property
    def good(self) -> bool:
        return (
            not off_topic_title(self.title)
            and self.posts >= MIN_POSTS
            and self.lead_share >= MIN_LEAD_SHARE
            and (self.days_silent is None or self.days_silent <= MAX_SILENCE_DAYS)
            and (self.subscribers == 0 or self.subscribers >= MIN_SUBSCRIBERS)
        )

    def note(self, found_via: str) -> str:
        silent = f", последний пост {self.days_silent:.0f} дн. назад" if self.days_silent is not None else ""
        subs = f", подписчиков {self.subscribers}" if self.subscribers else ""
        return f"Доля заказов {self.lead_share:.0%} из {self.posts} постов{subs}{silent}. Найден: {found_via}"


def parse_counter(value: str) -> int:
    value = value.strip().upper().replace(" ", "")
    mult = 1
    if value.endswith("K"):
        mult, value = 1000, value[:-1]
    elif value.endswith("M"):
        mult, value = 1_000_000, value[:-1]
    try:
        return int(float(value) * mult)
    except ValueError:
        return 0


def channel_info(html: str) -> tuple[str, int]:
    title = _TITLE.search(html)
    counter = _COUNTER.search(html)
    return (
        re.sub(r"<[^>]+>", "", title.group(1)).strip() if title else "",
        parse_counter(counter.group(1)) if counter else 0,
    )


def extract_mentions(html: str, own: str = "") -> set[str]:
    found = set()
    for m in _MENTION.finditer(html):
        name = (m.group(1) or m.group(2) or "").lower()
        if not name or name == own.lower() or name.endswith(_SKIP_SUFFIX):
            continue
        found.add(name)
    return found


def _is_our_order(text: str) -> bool:
    """Строже, чем фильтр конвейера: нужен сильный сигнал темы (бот, автоматизация, ИИ…)
    или сайт/приложение вместе с явной потребностью. Слова «сайт» в посте таргетолога мало."""
    m = match(text)
    if not m.matched:
        return False
    return any(c not in WEAK_CATEGORIES for c in m.categories) or (
        m.need and bool({"website", "app"} & set(m.categories)))


def off_topic_title(title: str) -> bool:
    return any(p.search(title) for p in _VETO) or bool(
        re.search(r"(?<!\w)(маркетинг|реклам|копирайт|таргет|seo|smm|дизайн|hr)", title, re.I))


def evaluate_posts(username: str, posts: list[Post], title: str = "", subscribers: int = 0) -> Evaluation:
    texts = [p for p in posts if p.text and len(p.text) > 30]
    leads = sum(1 for p in texts if _is_our_order(p.text))
    dates = [p.published_at for p in texts if p.published_at]
    silent = None
    if dates:
        last = max(d if d.tzinfo else d.replace(tzinfo=UTC) for d in dates)
        silent = (datetime.now(UTC) - last).total_seconds() / 86400
    return Evaluation(username, title, subscribers, len(texts), leads / len(texts) if texts else 0.0, silent)


async def evaluate_web(client: httpx.AsyncClient, username: str) -> tuple[Evaluation, str]:
    resp = await client.get(f"https://t.me/s/{username}")
    if resp.status_code != 200 or "tgme_widget_message" not in resp.text:
        return Evaluation(username), ""
    title, subs = channel_info(resp.text)
    return evaluate_posts(username, parse_preview(resp.text), title, subs), resp.text


async def evaluate_telethon(tg, username: str) -> Evaluation:
    entity = await tg.get_entity(username)
    messages = await tg.get_messages(entity, limit=40)
    posts = [Post(external_id=str(m.id), text=m.message or "", published_at=m.date) for m in messages]
    subs = getattr(entity, "participants_count", 0) or 0
    return evaluate_posts(username, posts, getattr(entity, "title", "") or username, subs)


async def search_telethon(tg, queries: list[str]) -> dict[str, str]:
    """Публичные каналы и группы по темам: {username: запрос}."""
    from telethon.errors import FloodWaitError
    from telethon.tl.functions.contacts import SearchRequest

    found: dict[str, str] = {}
    for q in queries:
        try:
            result = await tg(SearchRequest(q=q, limit=20))
        except FloodWaitError as exc:
            await asyncio.sleep(exc.seconds + 1)
            continue
        for chat in result.chats:
            username = getattr(chat, "username", None)
            if username:
                found.setdefault(username.lower(), f"поиск «{q}»")
        await asyncio.sleep(2)
    return found


async def discover(sessionmaker, client: httpx.AsyncClient, tg=None, max_candidates: int = 60) -> list[Evaluation]:
    """Один проход поиска. Возвращает добавленных кандидатов."""
    async with sessionmaker() as session:
        known = {s.address.lower() for s in (await session.execute(
            select(Source).where(Source.kind == "telegram"))).scalars()}
        active = [s.address for s in (await session.execute(
            select(Source).where(Source.kind == "telegram", Source.status == "active"))).scalars()]

    # 1. Упоминания в уже подключённых каналах
    candidates: dict[str, str] = {}
    for address in active:
        try:
            resp = await client.get(f"https://t.me/s/{address}")
        except httpx.HTTPError:
            continue
        for name in extract_mentions(resp.text, own=address):
            if name not in known:
                candidates.setdefault(name, f"упоминание в @{address}")
        await asyncio.sleep(1)

    # 2. Поиск по темам через аккаунт (если он подключён)
    if tg is not None:
        for name, via in (await search_telethon(tg, SEARCH_QUERIES)).items():
            if name not in known:
                candidates.setdefault(name, via)

    added: list[Evaluation] = []
    for name, via in list(candidates.items())[:max_candidates]:
        try:
            ev, _ = await evaluate_web(client, name)
            if ev.posts == 0 and tg is not None:  # группа: веб-превью нет, читаем через аккаунт
                ev = await evaluate_telethon(tg, name)
        except Exception as exc:
            log.info("Кандидат @%s не оценён: %s", name, exc)
            continue
        if ev.posts == 0:
            continue
        # Неподходящие тоже запоминаем (статус «отклонён»), чтобы не проверять их каждый раз
        async with sessionmaker() as session:
            session.add(Source(kind="telegram", address=name, title=ev.title or name,
                               status=SOURCE_CANDIDATE if ev.good else SOURCE_REJECTED, note=ev.note(via)))
            await session.commit()
        if ev.good:
            added.append(ev)
        await asyncio.sleep(1.5)
    return added
