"""Конвейер: пост → сырая запись → дубли → префильтр → модель → регион → заказ → уведомление."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import bait
from ..collectors.base import Post
from ..config import Settings
from ..db import Lead, LLMCache, RawPost, Source
from .budget import extract_budget
from .classifier import Classifier, LLMRefused, Verdict, feedback_block
from .dedup import is_near_duplicate, is_same_order, simhash, text_hash
from .prefilter import passes, strict_passes
from .scoring import freshness, score

log = logging.getLogger(__name__)

Notifier = Callable[[Lead, Source], Awaitable[int | None]]  # возвращает id сообщения

# Категории префильтра → категории модели (когда модель выключена)
_PREFILTER_TO_CATEGORY = {"dev": "it_other"}


@dataclass
class Stats:
    collected: int = 0
    new_leads: int = 0
    duplicates: int = 0
    rejected: int = 0
    notified: int = 0
    errors: list[str] = field(default_factory=list)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


class Pipeline:
    def __init__(self, settings: Settings, sessionmaker: async_sessionmaker,
                 classifier: Classifier | None, notifier: Notifier | None = None):
        self.settings = settings
        self.sessionmaker = sessionmaker
        self.classifier = classifier
        self.notifier = notifier
        self._examples: str | None = None

    async def _feedback_examples(self, session: AsyncSession) -> str:
        """Последние оценки 👍/👎 — по 6 каждого вида. Считаются раз на пачку постов."""
        if self._examples is None:
            async def last(rating: int) -> list[str]:
                rows = await session.execute(
                    select(Lead.summary, Lead.title).where(Lead.rating == rating)
                    .order_by(Lead.updated_at.desc()).limit(6))
                return [(s or t or "")[:160] for s, t in rows.all()]
            self._examples = feedback_block(await last(1), await last(-1))
        return self._examples

    async def _llm_calls_today(self, session: AsyncSession) -> int:
        since = datetime.now(UTC) - timedelta(days=1)
        return await session.scalar(select(func.count()).select_from(LLMCache).where(LLMCache.created_at >= since)) or 0

    async def _verdict(self, session: AsyncSession, h: str, text: str, hint: str) -> Verdict | None:
        cached = await session.get(LLMCache, h)
        if cached is not None:
            return Verdict.from_dict(cached.verdict)
        if self.classifier is None:
            return None
        if await self._llm_calls_today(session) >= self.settings.llm_daily_limit:
            log.warning("Дневной лимит вызовов модели исчерпан — пост оценён без модели")
            return None
        verdict = await self.classifier.classify(text, hint, await self._feedback_examples(session))
        session.add(LLMCache(text_hash=h, model=self.classifier.model, verdict=verdict.to_dict()))
        return verdict

    async def _find_duplicate_lead(self, session: AsyncSession, h: str, sh: int,
                                   text: str) -> Lead | None:
        """Уже известный заказ с тем же или почти тем же текстом.
        Текст, который раньше отсеяли, заново идёт через фильтр и модель: ошибка не должна
        повторяться (повтор того же текста модель не оплачивает — вердикт берётся из кэша)."""
        since = datetime.now(UTC) - timedelta(days=self.settings.dedup_window_days)
        lead_id = await session.scalar(
            select(RawPost.lead_id).where(RawPost.text_hash == h, RawPost.collected_at >= since,
                                          RawPost.lead_id.is_not(None)).limit(1))
        if lead_id:
            return await session.get(Lead, lead_id)
        recent = (await session.execute(
            select(Lead).where(Lead.created_at >= since)
        )).scalars().all()
        for lead in recent:
            if is_near_duplicate(lead.simhash, sh) or is_same_order(lead.text, text):
                return lead
        return None

    async def process(self, source_id: int, posts: list[Post]) -> Stats:
        stats = Stats()
        self._examples = None
        async with self.sessionmaker() as session:
            source = await session.get(Source, source_id)
            for post in posts:
                stats.collected += 1
                try:
                    await self._process_one(session, source, post, stats)
                    await session.commit()
                except LLMRefused as exc:
                    await session.rollback()
                    stats.errors.append(f"{post.url}: модель отказалась ({exc})")
                except Exception as exc:  # один битый пост не должен ронять весь источник
                    await session.rollback()
                    log.exception("Ошибка обработки %s", post.url)
                    stats.errors.append(f"{post.url}: {exc}")
        return stats

    async def _process_one(self, session: AsyncSession, source: Source, post: Post, stats: Stats) -> None:
        text = post.full_text
        exists = await session.scalar(select(RawPost.id).where(
            RawPost.source_id == source.id, RawPost.external_id == post.external_id))
        if exists:
            return
        h = text_hash(text)
        raw = RawPost(
            source_id=source.id, external_id=post.external_id, url=post.url, title=post.title,
            text=post.text, author=post.author, published_at=_aware(post.published_at), text_hash=h,
        )
        sh = simhash(text)
        # Ищем дубли до добавления записи: иначе autoflush найдёт её саму
        dup = await self._find_duplicate_lead(session, h, sh, text)
        session.add(raw)
        if dup is not None:
            raw.outcome, raw.lead_id = "duplicate", dup.id
            stats.duplicates += 1
            return

        chat = source.kind == "telegram" and bool((source.state or {}).get("megagroup"))
        ok, match = passes(text, order_feed=source.order_feed, chat=chat)
        if not ok:
            raw.outcome = f"prefilter_{match.hard or 'nomatch'}"
            stats.rejected += 1
            return

        # Приманки агрегаторов: текст как у настоящего заказа, поэтому смотрим на автора — до модели
        trap = await self._bait_reason(session, post, text, source, chat)
        if trap:
            raw.outcome = f"bait_{trap}"
            stats.rejected += 1
            return

        hint = f"{source.kind} {source.title or source.address}".strip()
        verdict = await self._verdict(session, h, text, hint)
        by_words = verdict is None
        if by_words:
            verdict = self._heuristic_verdict(match, source.order_feed, chat)

        if not verdict.is_lead:
            raw.outcome = (f"words_{verdict.reject_reason}" if by_words
                           else f"llm_{verdict.reject_reason or 'rejected'}")
            stats.rejected += 1
            return
        if verdict.region not in self.settings.regions() and not self.settings.any_region(source.address):
            raw.outcome = f"region_{verdict.region}"
            stats.rejected += 1
            return

        extra = post.extra or {}
        hinted = extract_budget(f"{extra.get('budget_raw', '')} {text}")
        bmin = extra.get("budget_min") or verdict.budget_min or hinted.min
        bmax = extra.get("budget_max") or verdict.budget_max or hinted.max or bmin
        currency = extra.get("currency") or verdict.currency or hinted.currency or ("RUB" if bmin else "")
        published = _aware(post.published_at)

        lead = Lead(
            title=post.title or text.split("\n", 1)[0][:200],
            text=text,
            summary=verdict.summary or verdict.task,
            url=post.url,
            intent=verdict.intent,
            category=verdict.category,
            budget_min=bmin or None,
            budget_max=bmax or None,
            currency=currency,
            deadline=extra.get("deadline") or verdict.deadline,
            responses=extra.get("responses"),
            region=verdict.region,
            relevance=verdict.relevance,
            commercial=verdict.commercial,
            simhash=sh,
            published_at=published,
            first_source_id=source.id,
        )
        lead.score = score(
            relevance=verdict.relevance, commercial=verdict.commercial, intent=verdict.intent,
            published_at=published, budget=bmax or bmin, currency=currency, source_weight=source.weight,
            responses=extra.get("responses"),
        )
        session.add(lead)
        await session.flush()
        raw.outcome, raw.lead_id = "lead", lead.id
        stats.new_leads += 1

        if self._should_notify(lead) and self.notifier is not None:
            try:
                await self.notifier(lead, source)
                lead.notified_at = datetime.now(UTC)
                stats.notified += 1
            except Exception as exc:
                log.exception("Не удалось отправить уведомление")
                stats.errors.append(f"уведомление: {exc}")

    async def _bait_reason(self, session: AsyncSession, post: Post, text: str, source: Source,
                           chat: bool) -> str:
        if await bait.blocked_in(session, post.author, text):
            return "blocked"
        if await bait.is_serial_author(session, post.author, self.settings.bait_author_max_leads):
            return "serial"
        if source.kind == "telegram" and not source.order_feed and bait.has_bot_start_link(text):
            return "botlink"
        return ""

    def _should_notify(self, lead: Lead) -> bool:
        if lead.score < self.settings.notify_min_score:
            return False
        if lead.intent == "potential_need" and not self.settings.notify_potential_needs:
            return False
        return self.is_fresh(lead.published_at)

    def is_fresh(self, published: datetime | None, now: datetime | None = None) -> bool:
        """Свежий заказ: опубликован не раньше NOTIFY_MAX_AGE_HOURS назад. Дата неизвестна — считаем свежим:
        пост только что появился в источнике (старые посты первого прохода отсекает poll_source)."""
        if published is None:
            return True
        hours = self.settings.notify_max_age_hours
        if hours <= 0:
            return freshness(published, now) > 0
        now = now or datetime.now(UTC)
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        return now - published <= timedelta(hours=hours)

    @staticmethod
    def _heuristic_verdict(match, order_feed: bool, chat: bool) -> Verdict:
        """Модель выключена или лимит исчерпан: решаем по словам, строго и с осторожными оценками.
        Такие отказы видны в «Отсеянных» с пометкой «без модели»."""
        if not strict_passes(match, order_feed=order_feed, chat=chat):
            return Verdict(intent="not_lead", reject_reason=match.rejected or "noneed", tech_work=False)
        cat = _PREFILTER_TO_CATEGORY.get(match.categories[0], match.categories[0])
        return Verdict(
            task="", tech_work=True, employment="project",
            intent="direct_order" if (order_feed or match.need) else "potential_need",
            category=cat, region="unknown", relevance=60, commercial=50 if order_feed else 35,
            summary="",  # без модели в карточке показываем заголовок
        )
