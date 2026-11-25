import pytest

import lead_radar.replies as replies
from lead_radar.config import Settings
from lead_radar.db import Lead
from lead_radar.portfolio import pick_cases

GOOD = ("Здравствуйте! Сделаем Telegram-бота для записи в барбершоп: клиент выбирает мастера и время, "
        "оплачивает онлайн, а вы видите записи в таблице. Начнём со схемы диалога и списка услуг, потом "
        "подключим оплату и уведомления мастерам, в конце передадим бота и доступы вам. "
        "Подскажите, какой платёжный сервис вам удобнее — ЮKassa или CloudPayments?")


def lead(text="Нужен телеграм-бот для записи клиентов в барбершоп с онлайн-оплатой, бюджет 40 000 ₽",
         category="chatbot"):
    return Lead(id=1, text=text, category=category, budget_min=40000, budget_max=40000, currency="RUB", deadline="")


def test_good_draft_passes():
    issues, score, _ = replies.check(GOOD, lead(), [])
    assert issues == [] and score >= replies.MIN_SCORE


def test_gate_catches_problems():
    bad = ("Здравствуйте! У нас богатый опыт, мы уже делали 15 таких ботов. Сделаем быстро. "
           "Когда начнём? Какой бюджет?")
    issues = replies.check(bad, lead(), [])[0]
    text = " ".join(issues)
    assert "коротко" in text and "вопросов 2" in text and "богатый опыт" in text
    assert "«15»" in text and "прошлый опыт" in text


def test_case_numbers_allowed_only_with_case():
    l = lead("Нужно автоматизировать учёт выработки на производстве в 1С, сканеры штрихкодов", "integration")
    cases = pick_cases(l.category, l.text)
    assert cases and cases[0].id == "qr-workshop"
    text = ("Здравствуйте! Сделаем учёт выработки по сканеру прямо в 1С: рабочий сканирует код листа, мастер "
            "подтверждает, данные сразу в базе. Похожую систему мы сделали для производства дверей — там мастер "
            "экономит около 790 часов в год. Начнём с разбора ваших документов и маршрутов. "
            "Какая у вас конфигурация 1С? https://anadept.tech/cases/qr-workshop/")
    assert replies.check(text, l, cases)[0] == []
    assert any("прошлый опыт" in i for i in replies.check(text.replace("790", "сотни"), l, [])[0])


def test_no_case_for_unrelated_order():
    assert pick_cases("app", "Нужна мобильная игра-раннер под iOS с монетизацией") == []


async def test_draft_rewrites_once(monkeypatch):
    calls = []

    async def fake_complete(settings, http, model, system, user, **kw):
        calls.append(user)
        return "Здравствуйте! Сделаем. Когда? Сколько?" if len(calls) == 1 else GOOD

    monkeypatch.setattr(replies, "complete", fake_complete)
    d = await replies.draft_reply(Settings(), None, lead())
    assert d.rewritten and d.ok and len(calls) == 2
    assert "вопросов 2" in calls[1]  # замечания проверки переданы в переделку


def test_choose_voice():
    s = Settings()
    small, big = lead(), lead()
    small.budget_min = small.budget_max = 8000
    big.budget_min = big.budget_max = 120000
    assert replies.choose_voice(s, small) == "solo"
    assert replies.choose_voice(s, big) == "team"
    byn = lead()
    byn.budget_min = byn.budget_max = 2000
    byn.currency = "BYN"  # ≈ 56 000 ₽
    assert replies.choose_voice(s, byn) == "team"
    unknown = lead()
    unknown.budget_min = unknown.budget_max = None
    assert replies.choose_voice(s, unknown, "kwork") == "solo"
    assert replies.choose_voice(s, unknown, "telegram") == "team"
    assert replies.choose_voice(Settings(reply_voice="team"), small) == "team"


async def test_voice_reaches_prompt(monkeypatch):
    systems = []

    async def fake_complete(settings, http, model, system, user, **kw):
        systems.append(system)
        return GOOD

    monkeypatch.setattr(replies, "complete", fake_complete)
    d = await replies.draft_reply(Settings(), None, lead(), voice="solo")
    assert d.voice == "solo" and "первого лица одного исполнителя" in systems[0]


def test_portfolio_link_only_for_solo():
    from lead_radar.portfolio import CASES

    s = Settings(portfolio_url="https://t.me/demo_bot/portfolio")
    assert replies.portfolio_link(s, [CASES[0]], "solo") == f"https://t.me/demo_bot/portfolio?startapp={CASES[0].id}"
    assert replies.portfolio_link(s, [], "solo") == "https://t.me/demo_bot/portfolio"
    assert replies.portfolio_link(s, [], "solo", "Нужен парсер Wildberries и Ozon с выгрузкой цен") == \
        "https://t.me/demo_bot/portfolio?startapp=marketplace-parser"
    assert replies.portfolio_link(s, [CASES[0]], "team") == ""


def test_solo_uses_only_own_projects():
    from lead_radar.portfolio import pick_cases

    text = "Нужно автоматизировать учёт выработки на производстве в 1С, сканеры штрихкодов"
    assert pick_cases("integration", text)[0].id == "qr-workshop"
    assert pick_cases("integration", text, solo_only=True) == []
