"""Защита от «приманок»: заказов, которые публикуют агрегаторы и перекупщики.

Как это выглядит: в группе появляется обычный на вид заказ от подставного аккаунта. На отклик
«заказчик» отвечает рекламой своего бота («заказ реальный, откроется без подписок, каждый
заказ разобран нейросетью…» и ссылка t.me/…Bot?start=…). Текст самого заказа не отличить
от настоящего, поэтому ловим приманки по автору:

- чёрный список авторов (KV `blocked_authors`): пополняется автоматически, когда на отклик
  пришёл рекламный ответ, и вручную — кнопкой «🪤 Приманка» под карточкой;
- серийный автор: больше `BAIT_AUTHOR_MAX_LEADS` разных заказов за неделю от одного человека —
  так ведут себя перекупщики, а не заказчики (один заказ в нескольких группах — это дубль, не серия);
- в группах и чатах — пост со ссылкой на бота с параметром ?start= (реферальная ссылка).
"""

import json
import logging
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from .db import KV, Feedback, Lead, RawPost, Reply

log = logging.getLogger(__name__)

BLOCK_KEY = "blocked_authors"

_MENTION = re.compile(r"(?<![\w@/])@([A-Za-z][A-Za-z0-9_]{3,31})(?!\w)")
_LINK = re.compile(r"(?:https?://)?t(?:elegram)?\.me/([A-Za-z][A-Za-z0-9_]{3,31})(?![\w])")
# Реферальная ссылка на бота: t.me/SomethingBot?start=… или ?startapp=…
BOT_START_LINK = re.compile(r"t(?:elegram)?\.me/[A-Za-z0-9_]{2,}bot/?\?start(?:app|group)?=", re.IGNORECASE)
_BOT_LINK = re.compile(r"t(?:elegram)?\.me/[A-Za-z0-9_]{2,}bot(?![A-Za-z0-9_])", re.IGNORECASE)

# Фразы рекламного ответа агрегатора
AD_PHRASES = [
    "прорекламировал", "рекламирую свой", "без подписок", "без подписки", "пишет отклики",
    "пишет отклик за", "пишет за вас", "заполняешь один раз", "заполняете один раз", "реальный заказ",
    "не фейк", "фейков не бывает", "заранее разобран", "разобран нейросетью", "реферальн",
    "откроется сразу", "заказы в боте", "все заказы в", "доступ к заказам",
]
_AD = [re.compile(r"(?<!\w)" + re.escape(p), re.IGNORECASE) for p in AD_PHRASES]


def norm(name: str) -> str:
    return (name or "").strip().lstrip("@").lower()


def usernames(text: str) -> set[str]:
    """Все @username и t.me/username из текста, в нижнем регистре."""
    text = text or ""
    return {m.group(1).lower() for m in _MENTION.finditer(text)} | {m.group(1).lower() for m in _LINK.finditer(text)}


def has_bot_start_link(text: str) -> bool:
    return bool(BOT_START_LINK.search(text or ""))


def is_bait_reply(text: str) -> bool:
    """Ответ на отклик — реклама чужого сервиса, а не разговор о заказе.

    Ссылка на бота сама по себе не приманка: заказчик может прислать своего бота на доработку.
    Приманка — реферальная ссылка (?start=), ссылка на бота вместе с рекламной фразой
    или две рекламные фразы. Общие слова («бесплатно», «нейросеть», «мой бот») не считаются.
    """
    text = text or ""
    if has_bot_start_link(text):
        return True
    phrases = sum(1 for p in _AD if p.search(text))
    if _BOT_LINK.search(text) and phrases >= 1:
        return True
    return phrases >= 2


async def blocked(session) -> dict[str, str]:
    """Чёрный список: имя → причина."""
    kv = await session.get(KV, BLOCK_KEY)
    if kv is None or not kv.value:
        return {}
    try:
        data = json.loads(kv.value)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


async def block(session, name: str, reason: str) -> bool:
    """Добавить автора в чёрный список. Возвращает True, если его там ещё не было."""
    name = norm(name)
    if not name:
        return False
    data = await blocked(session)
    if name in data:
        return False
    data[name] = f"{reason} · {datetime.now(UTC):%Y-%m-%d}"
    kv = await session.get(KV, BLOCK_KEY) or KV(key=BLOCK_KEY)
    kv.value = json.dumps(data, ensure_ascii=False)
    session.add(kv)
    return True


async def unblock(session, name: str) -> bool:
    name = norm(name)
    data = await blocked(session)
    if data.pop(name, None) is None:
        return False
    kv = await session.get(KV, BLOCK_KEY)
    kv.value = json.dumps(data, ensure_ascii=False)
    return True


async def blocked_in(session, author: str, text: str) -> str:
    """Имя из чёрного списка среди автора поста и контактов в тексте (или пустая строка)."""
    data = await blocked(session)
    if not data:
        return ""
    for name in [norm(author), *sorted(usernames(text))]:
        if name and name in data:
            return name
    return ""


async def is_serial_author(session, author: str, max_leads: int, days: int = 7) -> bool:
    """Автор уже опубликовал больше max_leads разных заказов за последние дни."""
    author = norm(author)
    if not author or max_leads <= 0:
        return False
    since = datetime.now(UTC) - timedelta(days=days)
    n = await session.scalar(
        select(func.count(func.distinct(RawPost.lead_id))).where(
            func.lower(RawPost.author) == author, RawPost.outcome == "lead",
            RawPost.lead_id.is_not(None), RawPost.collected_at >= since)) or 0
    return n >= max_leads


async def mark_lead_bait(session, lead: Lead) -> None:
    lead.status, lead.rating = "junk", -1
    lead.updated_at = datetime.now(UTC)
    session.add(Feedback(lead_id=lead.id, rating=-1, reason="приманка агрегатора"))


async def handle_incoming(app, username: str, text: str) -> str:
    """Личное сообщение от человека, которому мы отправили отклик.

    Рекламный ответ — автор в чёрный список, заказ в мусор, владельцу сообщение.
    Обычный ответ — просто пересылаем владельцу, чтобы не пропустить заказчика.
    Возвращает "bait", "reply" или "" (писал не тот, кому мы откликались).
    """
    name = norm(username)
    if not name:
        return ""
    async with app.sessionmaker() as session:
        reply = await session.scalar(
            select(Reply).where(func.lower(Reply.contact) == name, Reply.send_status == "sent")
            .order_by(Reply.sent_at.desc()).limit(1))
        if reply is None:
            return ""
        if not is_bait_reply(text):
            await session.commit()
            kind = "reply"
        else:
            await block(session, name, "рекламный ответ на отклик")
            lead = await session.get(Lead, reply.lead_id)
            if lead is not None:
                await mark_lead_bait(session, lead)
            await session.commit()
            kind = "bait"
    excerpt = text if len(text) <= 600 else text[:600] + "…"
    if kind == "bait":
        message = (f"🪤 @{name} ответил на отклик рекламой — это приманка агрегатора, а не заказчик. "
                   f"Автор в чёрном списке, его заказы больше не придут, заказ помечен как мусор.\n\n{excerpt}")
    else:
        message = f"💬 @{name} ответил на отклик:\n\n{excerpt}"
    try:
        await app.bot.send_text(message)
    except Exception:
        log.warning("Не удалось сообщить об ответе на отклик", exc_info=True)
    return kind


def watch_private_messages(app) -> None:
    """Подписка на личные сообщения аккаунта: ответы на наши отклики."""
    if app.telethon is None:
        return
    from telethon import events

    @app.telethon.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
    async def _on_private(event):  # pragma: no cover — нужен живой Telegram
        try:
            sender = await event.get_sender()
            if sender is None or getattr(sender, "bot", False):
                return
            await handle_incoming(app, getattr(sender, "username", "") or "", event.raw_text or "")
        except Exception:
            log.exception("Ошибка обработки входящего сообщения")
