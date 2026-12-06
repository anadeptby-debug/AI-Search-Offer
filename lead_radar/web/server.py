"""Веб-панель: лента заказов, карточка, источники, статистика. Один пользователь, вход по паролю."""

import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import selectinload
from starlette.middleware.sessions import SessionMiddleware

from ..app import enabled_kinds, pause_unsupported_sources
from ..config import Settings, get_settings
from ..db import (
    LEAD_STATUSES,
    Feedback,
    Lead,
    LLMCache,
    RawPost,
    Reply,
    Source,
    create_schema,
    make_engine,
    make_sessionmaker,
)
from ..notify.telegram_bot import format_budget
from ..pipeline.budget import extract_budget
from ..pipeline.classifier import CATEGORY_LABELS, INTENT_LABELS
from ..pipeline.dedup import simhash
from ..pipeline.prefilter import match as word_match
from ..pipeline.process import _PREFILTER_TO_CATEGORY
from ..pipeline.scoring import score as calc_score
from ..collectors.base import http_client
from ..portfolio import CASES
from ..reasons import GROUPS, NOT_REJECTED, reason_label
from ..replies import draft_reply

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
TEMPLATES.env.globals.update(
    STATUSES=LEAD_STATUSES, CATEGORIES=CATEGORY_LABELS, INTENTS=INTENT_LABELS, format_budget=format_budget,
)
PAGE = 50
SOURCE_KINDS = {
    "telegram": "Telegram", "vk": "ВКонтакте", "fl": "FL.ru", "kwork": "Kwork",
    "freelance_ru": "Freelance.ru", "freelancehunt": "Freelancehunt",
}
TEMPLATES.env.globals["SOURCE_KINDS"] = SOURCE_KINDS
TEMPLATES.env.globals["GROUPS"] = GROUPS
TEMPLATES.env.globals["VOICES"] = {"solo": "от себя (я)", "team": "от команды (мы)"}
TEMPLATES.env.filters["reason"] = reason_label


def _ago(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    minutes = int((datetime.now(UTC) - dt).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 0)} мин назад"
    if minutes < 60 * 24:
        return f"{minutes // 60} ч назад"
    return dt.astimezone().strftime("%d.%m.%Y")


TEMPLATES.env.filters["ago"] = _ago


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    kinds = enabled_kinds(settings)  # Telegram, а с VK_TOKEN — ещё ВКонтакте
    TEMPLATES.env.globals["ENABLED_SOURCE_KINDS"] = kinds
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await create_schema(engine)
        await pause_unsupported_sources(sm, kinds)
        yield
        await engine.dispose()

    app = FastAPI(title="Lead Radar", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, max_age=60 * 60 * 24 * 30,
                       https_only=settings.public_url.startswith("https"), same_site="lax")

    async def session_dep():
        async with sm() as session:
            yield session

    def auth(request: Request) -> None:
        if not request.session.get("ok"):
            raise HTTPException(status_code=303, headers={"Location": "/login"})

    def csrf_ok(request: Request, token: str) -> None:
        if not token or not secrets.compare_digest(token, request.session.get("csrf", "")):
            raise HTTPException(status_code=400, detail="Форма устарела, обновите страницу")

    def render(request: Request, name: str, **ctx) -> HTMLResponse:
        if "csrf" not in request.session:
            request.session["csrf"] = secrets.token_urlsafe(16)
        return TEMPLATES.TemplateResponse(request, name, {"csrf": request.session.get("csrf"), **ctx})

    # ---------- вход ----------

    @app.get("/login", response_class=HTMLResponse)
    async def login_form(request: Request):
        return render(request, "login.html", error="" if settings.admin_password else
                      "Задайте ADMIN_PASSWORD в .env и перезапустите панель.")

    @app.post("/login")
    async def login(request: Request, password: str = Form("")):
        if settings.admin_password and secrets.compare_digest(password, settings.admin_password):
            request.session["ok"] = True
            request.session["csrf"] = secrets.token_urlsafe(16)
            return RedirectResponse("/", status_code=303)
        return render(request, "login.html", error="Неверный пароль")

    @app.post("/logout")
    async def logout(request: Request):
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    # ---------- лента ----------

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(auth)])
    async def feed(request: Request, session=Depends(session_dep), status: str = "active", intent: str = "",
                   category: str = "", source: str = "", q: str = "", min_score: int = 0, page: int = 1):
        stmt = select(Lead)
        if status == "active":
            stmt = stmt.where(Lead.status.in_(["new", "seen", "in_work"]))
        elif status:
            stmt = stmt.where(Lead.status == status)
        if intent:
            stmt = stmt.where(Lead.intent == intent)
        if category:
            stmt = stmt.where(Lead.category == category)
        if source.isdigit():
            stmt = stmt.where(Lead.id.in_(select(RawPost.lead_id).where(RawPost.source_id == int(source))))
        if q:
            like = f"%{q}%"
            stmt = stmt.where(or_(Lead.text.ilike(like), Lead.summary.ilike(like), Lead.title.ilike(like)))
        if min_score:
            stmt = stmt.where(Lead.score >= min_score)
        total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
        page = max(1, page)
        leads = (await session.execute(
            stmt.options(selectinload(Lead.first_source)).order_by(Lead.created_at.desc()).offset((page - 1) * PAGE).limit(PAGE)
        )).scalars().all()
        counts = dict((await session.execute(
            select(RawPost.lead_id, func.count()).where(RawPost.lead_id.in_([lead.id for lead in leads]))
            .group_by(RawPost.lead_id)
        )).all())
        sources = (await session.execute(select(Source).order_by(Source.kind, Source.title))).scalars().all()
        return render(request, "feed.html", leads=leads, counts=counts, sources=sources, total=total, page=page,
                      pages=max(1, (total + PAGE - 1) // PAGE),
                      f={"status": status, "intent": intent, "category": category, "source": source, "q": q,
                         "min_score": min_score or ""})

    @app.get("/leads/{lead_id}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    async def lead_detail(request: Request, lead_id: int, session=Depends(session_dep)):
        lead = await session.get(Lead, lead_id)
        if lead is None:
            raise HTTPException(404)
        posts = (await session.execute(
            select(RawPost, Source).join(Source).where(RawPost.lead_id == lead_id).order_by(RawPost.collected_at)
        )).all()
        if lead.status == "new":
            lead.status = "seen"
            await session.commit()
        reply = await session.scalar(select(Reply).where(Reply.lead_id == lead_id).order_by(Reply.id.desc()).limit(1))
        case_titles = {c.id: (c.title, c.url) for c in CASES}
        return render(request, "lead.html", lead=lead, posts=posts, reply=reply, case_titles=case_titles,
                      error=request.query_params.get("error", ""))

    @app.post("/leads/{lead_id}/reply", dependencies=[Depends(auth)])
    async def make_reply(request: Request, lead_id: int, session=Depends(session_dep), csrf: str = Form(""),
                         voice: str = Form("auto")):
        csrf_ok(request, csrf)
        lead = await session.get(Lead, lead_id)
        if lead is None:
            raise HTTPException(404)
        source = await session.get(Source, lead.first_source_id) if lead.first_source_id else None
        try:
            async with http_client() as http:
                d = await draft_reply(settings, http, lead, voice=voice, source_kind=source.kind if source else "")
        except Exception as exc:
            from urllib.parse import quote
            return RedirectResponse(f"/leads/{lead_id}?error={quote(str(exc)[:200])}#reply", status_code=303)
        from ..outreach import contact_for_lead

        session.add(Reply(lead_id=lead_id, draft=d.text, final=d.text, score=d.score, issues=d.issues,
                          findings=d.findings, cases=d.cases, model=settings.reply_model, voice=d.voice,
                          contact=await contact_for_lead(session, lead)))
        await session.commit()
        return RedirectResponse(f"/leads/{lead_id}#reply", status_code=303)

    @app.post("/replies/{reply_id}", dependencies=[Depends(auth)])
    async def save_reply(request: Request, reply_id: int, session=Depends(session_dep), csrf: str = Form(""),
                         final: str = Form(""), action: str = Form("save")):
        csrf_ok(request, csrf)
        reply = await session.get(Reply, reply_id)
        if reply is None:
            raise HTTPException(404)
        if reply.send_status != "sent":
            reply.final = final
        if action == "send" and reply.contact and reply.send_status != "sent":
            # Отправит процесс радара (у него сессия Telegram), обычно в течение 10–20 секунд
            reply.send_status, reply.send_error = "queued", ""
        if action == "sent":
            reply.sent_at = datetime.now(UTC)
            lead = await session.get(Lead, reply.lead_id)
            lead.status = "replied"
        await session.commit()
        return RedirectResponse(f"/leads/{reply.lead_id}#reply", status_code=303)

    @app.post("/leads/{lead_id}", dependencies=[Depends(auth)])
    async def lead_update(request: Request, lead_id: int, session=Depends(session_dep), csrf: str = Form(""),
                          status: str = Form(""), rating: str = Form(""), notes: str | None = Form(None),
                          back: str = Form("")):
        csrf_ok(request, csrf)
        lead = await session.get(Lead, lead_id)
        if lead is None:
            raise HTTPException(404)
        if status in LEAD_STATUSES:
            lead.status = status
        if rating in ("1", "-1"):
            lead.rating = int(rating)
            session.add(Feedback(lead_id=lead.id, rating=int(rating)))
        if notes is not None:
            lead.notes = notes
        await session.commit()
        target = back if back.startswith("/") else f"/leads/{lead_id}"
        return RedirectResponse(target, status_code=303)

    # ---------- источники ----------

    @app.get("/sources", response_class=HTMLResponse, dependencies=[Depends(auth)])
    async def sources_page(request: Request, session=Depends(session_dep)):
        since = datetime.now(UTC) - timedelta(days=14)
        stats = {
            row[0]: row[1:]
            for row in (await session.execute(
                select(
                    RawPost.source_id,
                    func.count(),
                    func.sum(case((RawPost.outcome == "lead", 1), else_=0)),
                    func.sum(case((RawPost.outcome == "duplicate", 1), else_=0)),
                ).where(RawPost.collected_at >= since).group_by(RawPost.source_id)
            )).all()
        }
        good = dict((await session.execute(
            select(Lead.first_source_id, func.count()).where(Lead.rating == 1, Lead.created_at >= since)
            .group_by(Lead.first_source_id)
        )).all())
        sources = (await session.execute(select(Source).order_by(Source.status, Source.kind, Source.title))).scalars().all()
        return render(request, "sources.html", sources=sources, stats=stats, good=good)

    @app.post("/sources", dependencies=[Depends(auth)])
    async def source_add(request: Request, session=Depends(session_dep), csrf: str = Form(""),
                         kind: str = Form(...), address: str = Form(...), title: str = Form(""),
                         order_feed: bool = Form(False)):
        csrf_ok(request, csrf)
        address = address.strip()
        if kind == "telegram":
            address = address.removeprefix("https://").removeprefix("t.me/").lstrip("@").strip("/")
        if kind not in kinds:
            raise HTTPException(400, "Сейчас доступны только Telegram и ВКонтакте (с VK_TOKEN)")
        if not address:
            raise HTTPException(400, "Неверный источник")
        exists = await session.scalar(select(Source.id).where(Source.kind == kind, Source.address == address))
        if not exists:
            session.add(Source(kind=kind, address=address, title=title or address, order_feed=order_feed))
            await session.commit()
        return RedirectResponse("/sources", status_code=303)

    @app.post("/sources/{source_id}", dependencies=[Depends(auth)])
    async def source_update(request: Request, source_id: int, session=Depends(session_dep), csrf: str = Form(""),
                            status: str = Form(""), weight: str = Form(""), order_feed: str = Form("")):
        csrf_ok(request, csrf)
        src = await session.get(Source, source_id)
        if src is None:
            raise HTTPException(404)
        if status == "active" and src.kind not in kinds:
            raise HTTPException(400, "Сейчас доступны только Telegram и ВКонтакте (с VK_TOKEN)")
        if status in ("active", "paused", "rejected", "candidate"):
            src.status = status
        if weight:
            try:
                src.weight = max(0.3, min(1.5, float(weight.replace(",", "."))))
            except ValueError:
                pass
        if order_feed in ("0", "1"):
            src.order_feed = order_feed == "1"
        await session.commit()
        return RedirectResponse("/sources", status_code=303)

    # ---------- отсеянные ----------

    @app.get("/rejected", response_class=HTMLResponse, dependencies=[Depends(auth)])
    async def rejected_page(request: Request, session=Depends(session_dep), group: str = "", source: str = "",
                            q: str = "", days: int = 7, page: int = 1):
        since = datetime.now(UTC) - timedelta(days=max(1, min(days, 90)))
        stmt = (select(RawPost, Source).join(Source)
                .where(RawPost.collected_at >= since, RawPost.outcome.not_in(NOT_REJECTED)))
        if group in GROUPS:
            stmt = stmt.where(RawPost.outcome.startswith(group))
        if source.isdigit():
            stmt = stmt.where(RawPost.source_id == int(source))
        if q:
            like = f"%{q}%"
            stmt = stmt.where(or_(RawPost.text.ilike(like), RawPost.title.ilike(like)))
        total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
        page = max(1, page)
        rows = (await session.execute(
            stmt.order_by(RawPost.collected_at.desc()).offset((page - 1) * PAGE).limit(PAGE))).all()
        sources = (await session.execute(select(Source).order_by(Source.kind, Source.title))).scalars().all()
        return render(request, "rejected.html", rows=rows, total=total, page=page, sources=sources,
                      pages=max(1, (total + PAGE - 1) // PAGE),
                      f={"group": group, "source": source, "q": q, "days": days})

    @app.post("/rejected/{raw_id}/rescue", dependencies=[Depends(auth)])
    async def rescue(request: Request, raw_id: int, session=Depends(session_dep), csrf: str = Form(""),
                     back: str = Form("")):
        """«Это заказ»: пост из отсеянных становится заказом, ошибка запоминается как 👍."""
        csrf_ok(request, csrf)
        raw = await session.get(RawPost, raw_id)
        if raw is None:
            raise HTTPException(404)
        source = await session.get(Source, raw.source_id)
        text = f"{raw.title}\n{raw.text}".strip() if raw.title and not raw.text.startswith(raw.title) else raw.text
        m = word_match(text)
        cat = m.categories[0] if m.categories else "it_other"
        budget = extract_budget(text)
        lead = Lead(
            title=raw.title or text.split("\n", 1)[0][:200], text=text, url=raw.url, intent="direct_order",
            category=_PREFILTER_TO_CATEGORY.get(cat, cat), budget_min=budget.min, budget_max=budget.max,
            currency=budget.currency, region="unknown", relevance=70, commercial=50, simhash=simhash(text),
            published_at=raw.published_at, first_source_id=raw.source_id, rating=1, status="seen",
            notes=f"Возвращён из отсеянных. Причина отсева: {reason_label(raw.outcome)}",
        )
        lead.score = calc_score(relevance=70, commercial=50, intent="direct_order", published_at=raw.published_at,
                                budget=budget.max or budget.min, currency=budget.currency,
                                source_weight=source.weight if source else 1.0)
        session.add(lead)
        await session.flush()
        session.add(Feedback(lead_id=lead.id, rating=1, reason=f"возвращён из отсеянных: {raw.outcome}"))
        # Тот же текст в других источниках — к этому же заказу; неверный вердикт модели — из кэша
        same = (await session.execute(select(RawPost).where(RawPost.text_hash == raw.text_hash))).scalars().all()
        for r in same:
            if r.outcome not in ("lead", "lead_manual"):
                r.outcome, r.lead_id = ("lead_manual" if r.id == raw.id else "duplicate"), lead.id
        cached = await session.get(LLMCache, raw.text_hash)
        if cached is not None:
            await session.delete(cached)
        if raw.outcome == "lead_manual" and raw.author:
            from ..bait import unblock  # ошибочно заблокированный автор — снова в ленте
            await unblock(session, raw.author)
        await session.commit()
        target = back if back.startswith("/") else "/rejected"
        return RedirectResponse(target, status_code=303)

    @app.get("/export/eval.jsonl", dependencies=[Depends(auth)])
    async def export_eval(session=Depends(session_dep)):
        """Оценённые заказы в формате `lead-radar eval`: основа для проверки качества отбора."""
        import json

        rows = (await session.execute(
            select(Lead, Source).outerjoin(Source, Lead.first_source_id == Source.id).where(Lead.rating.is_not(None))
        )).all()
        lines = []
        for lead, src in rows:
            label = "junk" if lead.rating < 0 else ("need" if lead.intent == "potential_need" else "lead")
            chat = bool(src and src.kind == "telegram" and (src.state or {}).get("megagroup"))
            lines.append(json.dumps({"text": lead.text, "label": label, "order_feed": bool(src and src.order_feed),
                                     "chat": chat}, ensure_ascii=False))
        return Response("\n".join(lines) + "\n", media_type="application/x-ndjson",
                        headers={"Content-Disposition": "attachment; filename=lead-radar-eval.jsonl"})

    # ---------- статистика ----------

    @app.get("/stats", response_class=HTMLResponse, dependencies=[Depends(auth)])
    async def stats_page(request: Request, session=Depends(session_dep)):
        since = datetime.now(UTC) - timedelta(days=30)
        leads = (await session.execute(select(Lead).where(Lead.created_at >= since))).scalars().all()
        by_day: dict[str, int] = {}
        by_cat: dict[str, int] = {}
        for lead in leads:
            day = lead.created_at.astimezone().strftime("%d.%m")
            by_day[day] = by_day.get(day, 0) + 1
            by_cat[lead.category] = by_cat.get(lead.category, 0) + 1
        rated = [lead for lead in leads if lead.rating]
        outcomes = dict((await session.execute(
            select(RawPost.outcome, func.count()).where(RawPost.collected_at >= since).group_by(RawPost.outcome)
        )).all())
        statuses = {s: sum(1 for lead in leads if lead.status == s) for s in LEAD_STATUSES}
        return render(
            request, "stats.html", total=len(leads), by_day=sorted(by_day.items(), key=lambda kv: kv[0][3:] + kv[0][:2]),
            by_cat=sorted(by_cat.items(), key=lambda kv: -kv[1]), outcomes=sorted(outcomes.items(), key=lambda kv: -kv[1]),
            rated=len(rated), good=sum(1 for lead in rated if lead.rating > 0), statuses=statuses,
        )

    return app
