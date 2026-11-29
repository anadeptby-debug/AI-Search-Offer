"""Сборка компонентов и планировщик: каждый вид источника опрашивается со своим интервалом."""

import asyncio
import logging
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from sqlalchemy import select

from .collectors.base import Collector, http_client
from .collectors.exchanges import FLCollector, FreelancehuntCollector, FreelanceRuCollector, KworkCollector
from .collectors.telegram_web import TelegramWebCollector
from .collectors.vk import VKCollector
from .config import Settings
from .db import SOURCE_ACTIVE, Source, create_schema, make_engine, make_sessionmaker
from .notify.telegram_bot import TelegramBot
from .pipeline.classifier import make_classifier
from .pipeline.process import Pipeline, Stats
from .sources_seed import EXCHANGES, TELEGRAM_CHANNELS, VK_SEARCHES

log = logging.getLogger(__name__)

EXCHANGE_KINDS = {"fl", "kwork", "freelance_ru", "freelancehunt"}


@dataclass
class App:
    settings: Settings
    http: httpx.AsyncClient
    sessionmaker: object
    pipeline: Pipeline
    bot: TelegramBot
    collectors: dict[str, Collector]
    telethon: object | None = None
    session_busy: bool = False

    async def close(self) -> None:
        await self.http.aclose()
        if self.telethon is not None:
            await self.telethon.disconnect()


async def build_app(settings: Settings, *, with_telethon: bool = True) -> App:
    engine = make_engine(settings.database_url)
    await create_schema(engine)
    sm = make_sessionmaker(engine)
    http = http_client()
    bot = TelegramBot(settings, http, sm)

    classifier = None
    if settings.llm_enabled:
        classifier = make_classifier(settings, http)
    pipeline = Pipeline(settings, sm, classifier, bot.notify if bot.enabled else None)
    if bot.enabled:
        pipeline.after_notify = bot.schedule_draft

    collectors: dict[str, Collector] = {
        "fl": FLCollector(http),
        "kwork": KworkCollector(http),
        "freelance_ru": FreelanceRuCollector(http),
        "freelancehunt": FreelancehuntCollector(http),
        "vk": VKCollector(http, settings.vk_token),
        "telegram": TelegramWebCollector(http),
    }
    telethon_client = None
    session_busy = False
    if with_telethon and settings.tg_api_id and settings.tg_api_hash:
        from .collectors.telegram_user import TelegramUserCollector, make_client

        telethon_client = make_client(settings.tg_session_path, settings.tg_api_id, settings.tg_api_hash)
        try:
            await telethon_client.connect()
            authorized = await telethon_client.is_user_authorized()
        except sqlite3.OperationalError:
            # Файл сессии держит другой процесс (обычно запущенный радар): работаем без аккаунта
            log.warning("Сессия Telegram занята другим процессом — группы и закрытые чаты сейчас не читаются, "
                        "каналы читаются через веб-превью.")
            telethon_client, authorized = None, False
            session_busy = True
        if authorized:
            from .collectors.telegram_hybrid import HybridTelegramCollector

            collectors["telegram"] = HybridTelegramCollector(
                collectors["telegram"], TelegramUserCollector(telethon_client), settings.tg_account_interval)
            log.info("Telegram: каналы — через веб-превью, группы и закрытые чаты — через аккаунт")
        elif not session_busy:
            log.warning("Сессия Telegram не авторизована — выполните `lead-radar login`. Пока читаем веб-превью.")
    app = App(settings, http, sm, pipeline, bot, collectors, telethon_client)
    app.session_busy = session_busy
    return app


async def seed_sources(sm) -> int:
    added = 0
    async with sm() as session:
        existing = {(s.kind, s.address) for s in (await session.execute(select(Source))).scalars()}
        for address, title, feed in TELEGRAM_CHANNELS:
            if ("telegram", address) not in existing:
                session.add(Source(kind="telegram", address=address, title=title, order_feed=feed))
                added += 1
        for kind, address, title, status, feed in EXCHANGES:
            if (kind, address) not in existing:
                session.add(Source(kind=kind, address=address, title=title, status=status, order_feed=feed))
                added += 1
        for q in VK_SEARCHES:
            if ("vk", f"search:{q}") not in existing:
                session.add(Source(kind="vk", address=f"search:{q}", title=f"VK поиск: {q}", status="paused"))
                added += 1
        await session.commit()
    return added


async def poll_source(app: App, source: Source) -> Stats:
    collector = app.collectors.get(source.kind)
    if collector is None:
        return Stats(errors=[f"нет сборщика для {source.kind}"])
    state = dict(source.state or {})
    first_time = not state
    try:
        posts = await collector.fetch(source.address, state)
        error = ""
    except Exception as exc:
        log.warning("Источник %s/%s: %s", source.kind, source.address, exc)
        posts, error = [], f"{type(exc).__name__}: {exc}"
    async with app.sessionmaker() as session:
        db_source = await session.get(Source, source.id)
        db_source.state = state
        db_source.last_error = error
        if not error:
            db_source.last_ok_at = datetime.now(UTC)
        await session.commit()
    if first_time and posts:
        # Первый проход: старые посты не нужны, берём только последние
        posts = posts[-15:]
    stats = await app.pipeline.process(source.id, posts) if posts else Stats()
    if error:
        stats.errors.append(error)
    return stats


async def active_sources(app: App, kinds: set[str]) -> list[Source]:
    async with app.sessionmaker() as session:
        rows = await session.execute(select(Source).where(Source.status == SOURCE_ACTIVE, Source.kind.in_(kinds)))
        return list(rows.scalars())


async def poll_group(app: App, kinds: set[str], pause: float = 1.5) -> Stats:
    total = Stats()
    for source in await active_sources(app, kinds):
        s = await poll_source(app, source)
        total.collected += s.collected
        total.new_leads += s.new_leads
        total.duplicates += s.duplicates
        total.rejected += s.rejected
        total.notified += s.notified
        total.errors += [f"{source.title or source.address}: {e}" for e in s.errors]
        await asyncio.sleep(pause)  # бережём источники
    return total


async def _loop(app: App, name: str, kinds: set[str], interval: int) -> None:
    while True:
        started = datetime.now(UTC)
        try:
            st = await poll_group(app, kinds)
            log.info("%s: собрано %d, новых заказов %d, дублей %d, отсеяно %d, уведомлений %d, ошибок %d",
                     name, st.collected, st.new_leads, st.duplicates, st.rejected, st.notified, len(st.errors))
        except Exception:
            log.exception("Цикл %s упал, повтор через интервал", name)
        elapsed = (datetime.now(UTC) - started).total_seconds()
        await asyncio.sleep(max(30, interval - elapsed))


async def _discover_loop(app: App, interval: int = 24 * 3600) -> None:
    from .discovery import discover

    await asyncio.sleep(600)  # не в момент старта
    while True:
        try:
            tg = app.telethon if app.telethon is not None and await app.telethon.is_user_authorized() else None
            added = await discover(app.sessionmaker, app.http, tg)
            if added:
                names = ", ".join(f"@{e.username}" for e in added[:10])
                await app.bot.send_text(f"Найдены новые источники ({len(added)}): {names}. "
                                        "Проверьте их в панели, раздел «Источники».")
        except Exception:
            log.exception("Поиск источников упал")
        await asyncio.sleep(interval)


async def _send_loop(app: App) -> None:
    from .outreach import send_loop

    await send_loop(app)


async def run_forever(settings: Settings) -> None:
    app = await build_app(settings)
    await seed_sources(app.sessionmaker)
    tasks = [
        _loop(app, "telegram", {"telegram"}, settings.poll_telegram),
        _loop(app, "биржи", EXCHANGE_KINDS, settings.poll_exchanges),
        _loop(app, "vk", {"vk"}, settings.poll_vk),
        app.bot.poll_updates_forever(),
        _discover_loop(app),
        _send_loop(app),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        await app.close()
