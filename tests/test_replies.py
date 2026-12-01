import pytest

import lead_radar.replies as replies
from lead_radar.config import Settings
from lead_radar.db import Lead
from lead_radar.portfolio import pick_cases

GOOD = ("Здравствуйте! Могу начать с прототипа: соберу сценарий записи прямо в Telegram, вы пройдёте его "
        "как клиент, и сразу будет видно, что поправить.\n\nЧто войдёт:\n\n1. Запись: мастер, услуга, время.\n"
        "2. Онлайн-оплата при записи.\n3. Список записей и отмена для админа.\n\n"
        "Какой платёжный сервис вам удобнее — ЮKassa или CloudPayments?")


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
    text = ("Здравствуйте! Начну с разбора ваших документов и маршрутов, потом сделаю учёт выработки по сканеру "
            "прямо в 1С.\n\nЧто войдёт:\n\n1. Сканирование кода листа рабочим.\n2. Подтверждение мастером.\n"
            "3. Данные сразу в базе 1С.\n\nПохожую систему мы сделали для производства дверей — там мастер "
            "экономит около 790 часов в год.\n\nКакая у вас конфигурация 1С?")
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
    assert replies.choose_voice(Settings(), lead()) == "solo"  # по умолчанию — от первого лица
    s = Settings(reply_voice="auto")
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


def test_format_and_portfolio_line():
    l = lead()
    bad = "Здравствуйте! Сделаю бота для записи с оплатой онлайн и напоминаниями, всё как вы описали, " * 3 + "Сколько мастеров?"
    assert any("Что войдёт" in i for i in replies.check(bad, l, [])[0])
    text = replies.finish(GOOD, Settings(), l, "telegram")
    assert text.endswith("Примеры работ — в профиле. https://t.me/portfoliomatvei_bot/portfolio?startapp=telegram-bot")
    assert replies.finish(GOOD, Settings(), l, "kwork").endswith("Примеры работ — в профиле.")
    assert "\n\n\n" not in text


async def test_draft_has_portfolio_line(monkeypatch):
    async def fake_complete(settings, http, model, system, user, **kw):
        assert "Что войдёт:" in system
        return GOOD

    monkeypatch.setattr(replies, "complete", fake_complete)
    d = await replies.draft_reply(Settings(), None, lead(), source_kind="telegram")
    assert d.ok and d.text.startswith("Здравствуйте!") and "portfoliomatvei_bot" in d.text
