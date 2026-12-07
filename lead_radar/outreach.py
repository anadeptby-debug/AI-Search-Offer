"""Отправка отклика заказчику в Telegram — по нажатию человека.

Человек смотрит черновик, при необходимости правит его и нажимает «Отправить». Отправку
выполняет процесс радара: только у него открыта сессия Telegram. Бот и панель лишь ставят
отклик в очередь (send_status = "queued"), а `send_loop` отправляет их с вашего аккаунта.

Ограничения, чтобы Telegram не счёл аккаунт спамером:
- только заказы, где в посте есть @username или ссылка t.me/… (на биржах так нельзя);
- не больше SEND_DAILY_LIMIT отправок за сутки;
- один отклик на заказ (повторно — только вручную).
"""

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from .db import Lead, RawPost, Reply, Source

log = logging.getLogger(__name__)

_MENTION = re.compile(r"(?<![\w@/])@([A-Za-z][A-Za-z0-9_]{3,31})(?!\w)")
_LINK = re.compile(r"(?:https?://)?t(?:elegram)?\.me/([A-Za-z][A-Za-z0-9_]{3,31})(?![\w/])")
_SKIP = {"joinchat", "addstickers", "share", "proxy", "iv"}


def find_contact(text: str, exclude: set[str] | None = None, links_only: bool = False) -> str:
    """Первый @username или t.me/username из текста, кроме ботов и самого канала-источника.
    links_only — только ссылки t.me: в постах ВКонтакте @имя — это страница VK, а не Telegram."""
    exclude = {e.lower().lstrip("@") for e in (exclude or set())}
    found = [] if links_only else [(m.start(), m.group(1)) for m in _MENTION.finditer(text or "")]
    found += [(m.start(), m.group(1)) for m in _LINK.finditer(text or "")]
    for _, name in sorted(found):
        low = name.lower()
        if low in exclude or low in _SKIP or low.endswith("bot"):
            continue
        return name
    return ""


async def contact_for_lead(session, lead: Lead) -> str:
    """Кому писать: контакт из текста заказа, иначе автор сообщения в группе Telegram."""
    rows = (await session.execute(
        select(RawPost, Source).join(Source).where(RawPost.lead_id == lead.id))).all()
    exclude = {src.address for _, src in rows if src.kind == "telegram"}
    from_telegram = any(src.kind == "telegram" for _, src in rows)
    contact = find_contact(lead.text, exclude, links_only=bool(rows) and not from_telegram)
    if contact:
        return contact
    for raw, src in rows:
        if src.kind == "telegram" and raw.author and raw.author.lower() not in exclude:
            if not raw.author.lower().endswith("bot"):
                return raw.author
    return ""


async def sent_today(session) -> int:
    since = datetime.now(UTC) - timedelta(days=1)
    return await session.scalar(
        select(func.count()).select_from(Reply).where(Reply.send_status == "sent", Reply.sent_at >= since)) or 0


async def send_one(app, reply: Reply, session) -> tuple[bool, str]:
    """Отправить один отклик из очереди. Возвращает (успех, текст для владельца)."""
    if not reply.contact:
        return False, "у заказа нет контакта в Telegram — отправьте вручную"
    if app.telethon is None:
        return False, "аккаунт Telegram не подключён к радару (lead-radar login)"
    if await sent_today(session) >= app.settings.send_daily_limit:
        return False, (f"достигнут лимит {app.settings.send_daily_limit} отправок за сутки — "
                       "это защита аккаунта, отправьте вручную или подождите")
    text = (reply.final or reply.draft).strip()
    if not text:
        return False, "пустой текст отклика"
    from telethon import errors

    try:
        await app.telethon.send_message(reply.contact, text)
    except errors.FloodWaitError as exc:
        return False, f"Telegram просит подождать {exc.seconds} с — попробуйте позже"
    except errors.PeerFloodError:
        return False, "Telegram временно ограничил сообщения новым людям — отправьте вручную"
    except (errors.UsernameNotOccupiedError, errors.UsernameInvalidError, ValueError):
        return False, f"пользователь @{reply.contact} не найден"
    except errors.RPCError as exc:
        return False, f"Telegram отказал: {exc.__class__.__name__}"
    return True, f"отправлено @{reply.contact}"


async def process_queue(app) -> int:
    """Один проход по очереди. Возвращает число отправленных."""
    sent = 0
    async with app.sessionmaker() as session:
        queued = (await session.execute(
            select(Reply).where(Reply.send_status == "queued").order_by(Reply.id).limit(5))).scalars().all()
        for reply in queued:
            ok, message = await send_one(app, reply, session)
            if ok:
                reply.send_status, reply.sent_at, reply.send_error = "sent", datetime.now(UTC), ""
                lead = await session.get(Lead, reply.lead_id)
                if lead is not None:
                    lead.status = "replied"
                sent += 1
            else:
                reply.send_status, reply.send_error = "failed", message
            await session.commit()
            try:
                await app.bot.report_send(reply, ok, message)
            except Exception:
                log.warning("Не удалось сообщить об отправке", exc_info=True)
            await asyncio.sleep(3)  # между отправками — пауза
    return sent


async def send_loop(app, interval: int = 10) -> None:
    while True:
        try:
            await process_queue(app)
        except Exception:
            log.exception("Очередь отправки упала, повтор")
        await asyncio.sleep(interval)
