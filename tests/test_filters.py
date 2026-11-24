from lead_radar.pipeline.budget import extract_budget
from lead_radar.pipeline.dedup import hamming, simhash, text_hash
from lead_radar.pipeline.prefilter import match, passes


def test_order_passes():
    ok, m = passes("Нужен телеграм-бот для записи клиентов в салон, бюджет 30 000 ₽", order_feed=False, chat=False)
    assert ok and "chatbot" in m.categories


def test_website_is_in_profile():
    ok, _ = passes("Требуется сделать сайт-каталог на Tilda с интеграцией amoCRM", order_feed=False, chat=False)
    assert ok


def test_self_promo_is_only_flagged():
    m = match("Меня зовут Иван, делаю ботов и сайты, моё портфолио по ссылке")
    assert "self_promo" in m.flags and not m.matched  # без модели — отказ
    ok, _ = passes("Меня зовут Иван, делаю ботов и сайты, моё портфолио по ссылке", order_feed=True, chat=False)
    assert ok  # с моделью — решает модель


def test_client_introducing_themself_reaches_model():
    text = "Здравствуйте, меня зовут Анна, нужен сайт для стоматологии с онлайн-записью"
    assert passes(text, order_feed=False, chat=False)[0]
    assert passes("Нужен бот для розыгрышей в Telegram-канале, с проверкой подписки", order_feed=False, chat=True)[0]


def test_marked_ad_always_rejected():
    ok, m = passes("Бесплатный курс по нейросетям! Регистрируйся по ссылке, erid: 123", order_feed=True, chat=False)
    assert not ok and m.hard == "ad"


def test_off_profile_title_veto_flag():
    text = "Графический дизайнер на маркетплейсы\nЖелательно умение работать с нейросетями"
    assert "veto" in match(text).flags


def test_staff_vacancy_flag():
    assert match("Python-разработчик в штат, оклад 200к, офис в Москве").rejected == "staff"


def test_chat_topic_is_enough_for_model_but_not_without_it():
    from lead_radar.pipeline.prefilter import strict_passes

    ok, m = passes("У нас 200 заявок в день из CRM, менеджеры уже не вывозят", order_feed=False, chat=True)
    assert ok  # тема есть — решает модель
    assert not passes("Всем доброе утро, отличная погода сегодня в Минске", order_feed=False, chat=True)[0]
    assert not strict_passes(match("Сегодня обновили интеграцию с CRM, всё летает"), order_feed=False, chat=True)


def test_short_abbreviations_whole_word_only():
    assert match("Нужна помощь с ИИ для обработки заявок").topic
    assert not match("Продаю велосипед, состояние отличное, самовывоз из центра").topic  # «ии» внутри слов


def test_budget_variants():
    assert extract_budget("Бюджет: от 30 000 до 60 000 ₽").min == 30000
    b = extract_budget("Оплата 500 BYN, срок неделя")
    assert (b.min, b.currency) == (500, "BYN")
    assert extract_budget("бюджет 50к руб").min == 50000
    assert extract_budget("без бюджета").min is None


def test_dedup_ignores_wrapping():
    a = "Новый заказ! Нужно сделать парсер сайта поставщика и выгрузку цен в Google Sheets каждый день. #заказ"
    b = "Нужно сделать парсер сайта поставщика и выгрузку цен в Google Sheets каждый день https://t.me/x/1"
    c = "Ищем дизайнера для логотипа кофейни, нужно три варианта в фирменных цветах заведения"
    assert hamming(simhash(a), simhash(b)) <= 6
    assert hamming(simhash(a), simhash(c)) > 6
    assert text_hash("Привет,  МИР!") == text_hash("привет мир")


def test_same_order_short_text_with_wrapper():
    from lead_radar.pipeline.dedup import is_same_order

    a = "Нужен телеграм-бот для записи клиентов в барбершоп с оплатой онлайн, бюджет 40 000 ₽"
    assert is_same_order(a, "Новый проект\n" + a + " #kwork")
    assert not is_same_order(a, "Нужен телеграм-бот для доставки суши с оплатой онлайн и интеграцией iiko")
