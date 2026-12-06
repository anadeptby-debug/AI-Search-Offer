"""Команды:
  lead-radar run        — сбор, обработка, уведомления и бот (основной процесс)
  lead-radar web        — веб-панель
  lead-radar login      — первый вход в Telegram-аккаунт для чтения
  lead-radar seed       — добавить стартовые источники
  lead-radar check      — один проход по всем активным источникам с отчётом (без уведомлений)
  lead-radar eval FILE  — проверка фильтра и модели на размеченном наборе
  lead-radar discover   — поиск новых Telegram-каналов и групп (попадут в панель кандидатами)
  lead-radar join       — вступить аккаунтом в рекомендованные каналы и чаты (до 10 в сутки)
"""

import argparse
import asyncio
import logging
import sys

from .config import get_settings


def _logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx пишет полные адреса, а в адресе Bot API есть токен
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("telethon").setLevel(logging.WARNING)


async def _login() -> None:
    from .collectors.telegram_user import make_client

    s = get_settings()
    if not s.tg_api_id or not s.tg_api_hash:
        sys.exit("Задайте TG_API_ID и TG_API_HASH (https://my.telegram.org → API development tools)")
    client = make_client(s.tg_session_path, s.tg_api_id, s.tg_api_hash)
    await client.start()  # спросит телефон и код из Telegram
    me = await client.get_me()
    print(f"Вошли как {me.first_name} (@{me.username}). Сессия сохранена в {s.tg_session_path}.session")
    await client.disconnect()


async def _seed() -> None:
    from .app import seed_sources
    from .db import create_schema, make_engine, make_sessionmaker

    s = get_settings()
    engine = make_engine(s.database_url)
    await create_schema(engine)
    print(f"Добавлено источников: {await seed_sources(make_sessionmaker(engine), s)}")


async def _check() -> None:
    from .app import ENABLED_SOURCE_KINDS, active_sources, build_app, poll_source, seed_sources

    s = get_settings()
    app = await build_app(s)
    if app.session_busy:
        print("Аккаунт Telegram занят запущенным радаром: каналы проверяю, группы и закрытые чаты — нет.\n"
              "Чтобы проверить и их: docker compose stop radar → lead-radar check → docker compose start radar.\n")
    app.pipeline.notifier = None  # проверка без уведомлений
    await seed_sources(app.sessionmaker, s)
    sources = await active_sources(app, ENABLED_SOURCE_KINDS)
    print(f"{'источник':45} {'собрано':>8} {'заказов':>8} {'дублей':>7} {'отсеяно':>8}  ошибка")
    for src in sources:
        st = await poll_source(app, src)
        err = st.errors[0][:60] if st.errors else ""
        print(f"{(src.title or src.address)[:45]:45} {st.collected:8} {st.new_leads:8} {st.duplicates:7} "
              f"{st.rejected:8}  {err}")
        await asyncio.sleep(1)
    await app.close()


async def _discover() -> None:
    from .app import build_app
    from .discovery import discover

    s = get_settings()
    app = await build_app(s)
    tg = app.telethon if app.telethon is not None and await app.telethon.is_user_authorized() else None
    added = await discover(app.sessionmaker, app.http, tg, auto_activate=s.discovery_auto_activate)
    print(f"Новых источников{' (подключены)' if s.discovery_auto_activate else ' (кандидаты)'}: {len(added)}")
    for ev in added:
        print(f"  @{ev.username} — {ev.title} ({ev.kind_label}): доля заказов {ev.lead_share:.0%}, "
              f"подписчиков {ev.subscribers}")
    await app.close()


async def _join(addresses: list[str], limit: int) -> None:
    from .app import build_app, seed_sources
    from .join import join_all
    from .sources_seed import JOIN_RECOMMENDED

    app = await build_app(get_settings())
    if app.session_busy:
        await app.close()
        sys.exit("Аккаунт занят запущенным радаром: docker compose stop radar → lead-radar join → docker compose start radar")
    if app.telethon is None:
        await app.close()
        sys.exit("Аккаунт Telegram не подключён: сначала lead-radar login")
    await seed_sources(app.sessionmaker, app.settings)
    targets = addresses or JOIN_RECOMMENDED
    print(f"Вступаю в {len(targets)} каналов и чатов, не больше {limit} за сутки, с паузами 45–120 с…")
    r = await join_all(app.telethon, app.sessionmaker, targets, limit=limit)
    print(f"Готово: вступил {len(r['joined'])}, заявок {len(r['requested'])}, уже был {len(r['already'])}, ошибок {len(r['failed'])}.")
    for name, why in r["failed"]:
        print(f"  @{name}: {why}")
    await app.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="lead-radar")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    sub.add_parser("web")
    sub.add_parser("login")
    sub.add_parser("seed")
    sub.add_parser("check")
    sub.add_parser("discover")
    jn = sub.add_parser("join")
    jn.add_argument("addresses", nargs="*", help="адреса без @; по умолчанию — рекомендованный список")
    jn.add_argument("--limit", type=int, default=10, help="не больше стольких вступлений в сутки")
    ev = sub.add_parser("eval")
    ev.add_argument("file")
    ev.add_argument("--no-llm", action="store_true", help="только префильтр, без вызовов модели")
    args = parser.parse_args()
    _logging()

    if args.cmd == "run":
        from .app import run_forever

        asyncio.run(run_forever(get_settings()))
    elif args.cmd == "web":
        import uvicorn

        s = get_settings()
        uvicorn.run("lead_radar.web.server:create_app", factory=True, host=s.web_host, port=s.web_port)
    elif args.cmd == "login":
        asyncio.run(_login())
    elif args.cmd == "seed":
        asyncio.run(_seed())
    elif args.cmd == "check":
        asyncio.run(_check())
    elif args.cmd == "discover":
        asyncio.run(_discover())
    elif args.cmd == "join":
        asyncio.run(_join(args.addresses, args.limit))
    elif args.cmd == "eval":
        from .evaluate import run_eval

        asyncio.run(run_eval(args.file, use_llm=not args.no_llm))


if __name__ == "__main__":
    main()
