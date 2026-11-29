"""Схема базы. PostgreSQL в проде, SQLite для тестов и локального запуска."""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


# Статусы источника
SOURCE_CANDIDATE, SOURCE_ACTIVE, SOURCE_PAUSED, SOURCE_REJECTED = "candidate", "active", "paused", "rejected"

# Статусы заказа
LEAD_STATUSES = {
    "new": "Новый",
    "seen": "Просмотрен",
    "in_work": "В работе",
    "replied": "Отклик отправлен",
    "won": "Выиграли",
    "lost": "Не взяли",
    "junk": "Мусор",
}


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # telegram, fl, kwork, freelance_ru, freelancehunt, vk
    address: Mapped[str] = mapped_column(String(255))  # @username, owner_id, «all»
    title: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default=SOURCE_ACTIVE)
    # Ленты, где каждый пост — заказ: фильтр по словам пропускаем, решает модель
    order_feed: Mapped[bool] = mapped_column(Boolean, default=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    note: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[dict] = mapped_column(JSON, default=dict)  # курсор сборщика (последний id и т.п.)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (UniqueConstraint("kind", "address"),)


class RawPost(Base):
    """Всё собранное как есть: для пересчёта, отладки и статистики источников."""

    __tablename__ = "raw_posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(String(512), default="")
    title: Mapped[str] = mapped_column(Text, default="")
    text: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(255), default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    text_hash: Mapped[str] = mapped_column(String(64), index=True)
    # Итог обработки: prefilter_rejected, duplicate, llm_rejected, region_rejected, lead, skipped
    outcome: Mapped[str] = mapped_column(String(32), default="")
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="SET NULL"))

    source: Mapped[Source] = relationship()

    __table_args__ = (UniqueConstraint("source_id", "external_id"),)


class Lead(Base):
    """Заказ после склейки дублей: одна запись на одну потребность клиента."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(Text, default="")
    text: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(512), default="")
    intent: Mapped[str] = mapped_column(String(32), default="")  # direct_order / potential_need
    category: Mapped[str] = mapped_column(String(32), default="other")
    budget_min: Mapped[int | None] = mapped_column(Integer)
    budget_max: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(8), default="")
    deadline: Mapped[str] = mapped_column(String(255), default="")
    responses: Mapped[int | None] = mapped_column(Integer)  # сколько откликов уже есть на бирже
    region: Mapped[str] = mapped_column(String(16), default="unknown")
    relevance: Mapped[int] = mapped_column(Integer, default=0)
    commercial: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[int] = mapped_column(Integer, default=0, index=True)
    status: Mapped[str] = mapped_column(String(16), default="new", index=True)
    simhash: Mapped[int] = mapped_column(BigInteger, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="SET NULL"))
    rating: Mapped[int | None] = mapped_column(Integer)  # 1 = релевантно, -1 = нет (ручная оценка)
    notes: Mapped[str] = mapped_column(Text, default="")

    posts: Mapped[list[RawPost]] = relationship(order_by=RawPost.collected_at, viewonly=True)
    first_source: Mapped[Source | None] = relationship()


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    rating: Mapped[int] = mapped_column(Integer)  # 1 / -1
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Reply(Base):
    """Черновик отклика: что предложила модель, что исправил человек, отправлен ли."""

    __tablename__ = "replies"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    draft: Mapped[str] = mapped_column(Text, default="")
    final: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[int] = mapped_column(Integer, default=0)
    issues: Mapped[list] = mapped_column(JSON, default=list)
    findings: Mapped[list] = mapped_column(JSON, default=list)
    cases: Mapped[list] = mapped_column(JSON, default=list)
    model: Mapped[str] = mapped_column(String(64), default="")
    voice: Mapped[str] = mapped_column(String(8), default="team")
    # Отправка заказчику в Telegram по кнопке: кому, статус ("" / queued / sent / failed), ошибка
    contact: Mapped[str] = mapped_column(String(64), default="", server_default="")
    send_status: Mapped[str] = mapped_column(String(16), default="", server_default="", index=True)
    send_error: Mapped[str] = mapped_column(Text, default="", server_default="")
    bot_message_id: Mapped[int | None] = mapped_column(Integer)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LLMCache(Base):
    """Вердикты модели по хэшу текста: повтор того же текста не стоит денег."""

    __tablename__ = "llm_cache"

    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(64))
    verdict: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class KV(Base):
    """Мелкое служебное состояние: offset бота и т.п."""

    __tablename__ = "kv"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=func.now())


def make_engine(url: str) -> AsyncEngine:
    if url.startswith("sqlite") and ":///" in url:
        path = url.split(":///", 1)[1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
    return create_async_engine(url, pool_pre_ping=not url.startswith("sqlite"))


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)


def _add_missing_columns(sync_conn) -> None:
    """Простая миграция: новые колонки моделей добавляются в уже существующие таблицы.
    Колонки должны допускать NULL или иметь server_default."""
    from sqlalchemy import inspect, text

    insp = inspect(sync_conn)
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing:
                continue
            ddl_type = col.type.compile(dialect=sync_conn.dialect)
            default = ""
            if col.server_default is not None:
                default = f" DEFAULT '{col.server_default.arg}'"
            sync_conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {ddl_type}{default}'))


async def create_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_add_missing_columns)
