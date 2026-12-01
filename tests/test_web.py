import re

from fastapi.testclient import TestClient

from lead_radar.config import Settings
from lead_radar.web.server import create_app


def test_login_and_pages(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/t.db", admin_password="pw", secret_key="k")
    with TestClient(create_app(settings)) as client:
        assert client.get("/", follow_redirects=False).status_code == 303
        assert "Неверный" in client.post("/login", data={"password": "nope"}).text
        r = client.post("/login", data={"password": "pw"})
        assert r.status_code == 200 and "Найдено" in r.text
        page = client.get("/sources").text
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        client.post("/sources", data={"csrf": csrf, "kind": "telegram", "address": "https://t.me/test_chan"})
        assert "test_chan" in client.get("/sources").text
        assert '<option value="vk">' not in page and '<option value="kwork">' not in page
        for kind in ("vk", "fl", "kwork", "freelance_ru", "freelancehunt"):
            assert client.post("/sources", data={"csrf": csrf, "kind": kind, "address": "x"}).status_code == 400
        assert client.post("/sources", data={"csrf": "bad", "kind": "telegram", "address": "x"}).status_code == 400
        assert client.get("/stats").status_code == 200
        assert client.get("/rejected").status_code == 200
        assert client.get("/export/eval.jsonl").status_code == 200


def test_rescue_from_rejected(tmp_path):
    import asyncio

    from lead_radar.db import Lead, LLMCache, RawPost, Source, create_schema, make_engine, make_sessionmaker

    url = f"sqlite+aiosqlite:///{tmp_path}/r.db"

    async def prepare():
        engine = make_engine(url)
        await create_schema(engine)
        async with make_sessionmaker(engine)() as s:
            s.add(Source(id=1, kind="fl", address="x", title="FL"))
            s.add(RawPost(id=1, source_id=1, external_id="1", title="Нужен сайт для клиники",
                          text="Здравствуйте, меня зовут Анна, нужен сайт, бюджет 50 000 ₽", text_hash="h",
                          outcome="llm_self_promo"))
            s.add(LLMCache(text_hash="h", model="m", verdict={}))
            await s.commit()
        await engine.dispose()

    asyncio.run(prepare())
    settings = Settings(database_url=url, admin_password="pw", secret_key="k")
    with TestClient(create_app(settings)) as client:
        client.post("/login", data={"password": "pw"})
        page = client.get("/rejected").text
        assert "Модель: самопиар исполнителя" in page
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        client.post("/rejected/1/rescue", data={"csrf": csrf})
        assert "Нужен сайт для клиники" in client.get("/").text
        assert "Нужен сайт для клиники" not in client.get("/rejected").text
        assert '"label": "lead"' in client.get("/export/eval.jsonl").text

    async def check():
        engine = make_engine(url)
        async with make_sessionmaker(engine)() as s:
            lead = await s.get(Lead, 1)
            assert lead.rating == 1 and lead.budget_min == 50000
            assert await s.get(LLMCache, "h") is None
        await engine.dispose()

    asyncio.run(check())


def test_existing_exchange_cannot_be_reactivated(tmp_path):
    import asyncio

    from lead_radar.db import Source, create_schema, make_engine, make_sessionmaker

    url = f"sqlite+aiosqlite:///{tmp_path}/old.db"

    async def prepare():
        engine = make_engine(url)
        await create_schema(engine)
        async with make_sessionmaker(engine)() as session:
            session.add(Source(id=1, kind="kwork", address="41", title="Старая биржа"))
            await session.commit()
        await engine.dispose()

    asyncio.run(prepare())
    with TestClient(create_app(Settings(database_url=url, admin_password="pw", secret_key="k"))) as client:
        client.post("/login", data={"password": "pw"})
        page = client.get("/sources").text
        assert 'value="paused" selected' in page
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        assert client.post("/sources/1", data={"csrf": csrf, "status": "active"}).status_code == 400


def test_web_generates_only_after_button_post(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    from lead_radar.db import Lead, Source, create_schema, make_engine, make_sessionmaker
    from lead_radar.replies import Draft

    url = f"sqlite+aiosqlite:///{tmp_path}/reply.db"

    async def prepare():
        engine = make_engine(url)
        await create_schema(engine)
        async with make_sessionmaker(engine)() as session:
            session.add(Source(id=1, kind="telegram", address="channel"))
            session.add(Lead(id=1, text="Нужен бот", first_source_id=1))
            await session.commit()
        await engine.dispose()

    asyncio.run(prepare())
    generate = AsyncMock(return_value=Draft(text="Текст отклика", score=95, voice="solo"))
    monkeypatch.setattr("lead_radar.web.server.draft_reply", generate)
    with TestClient(create_app(Settings(database_url=url, admin_password="pw", secret_key="k"))) as client:
        client.post("/login", data={"password": "pw"})
        page = client.get("/leads/1").text
        assert "Сгенерировать отклик" in page
        generate.assert_not_awaited()
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        assert client.post("/leads/1/reply", data={"csrf": "bad"}).status_code == 400
        generate.assert_not_awaited()
        response = client.post("/leads/1/reply", data={"csrf": csrf})
        assert "Текст отклика" in response.text
        generate.assert_awaited_once()
