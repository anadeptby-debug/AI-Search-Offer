"""Веб-панель: лента заказов, карточка, источники, статистика. Один пользователь, вход по паролю."""

import secrets
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import selectinload
from starlette.middleware.sessions import SessionMiddleware

from ..config import Settings, get_settings
from ..db import (
    LEAD_STATUSES,
    Feedback,
    Lead,
    RawPost,
    Source,
    create_schema,
    make_engine,
    make_sessionmaker,
)
from ..notify.telegram_bot import format_budget
from ..pipeline.classifier import CATEGORY_LABELS, INTENT_LABELS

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
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await create_schema(engine)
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
        return render(request, "lead.html", lead=lead, posts=posts)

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
        if kind not in SOURCE_KINDS or not address:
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
