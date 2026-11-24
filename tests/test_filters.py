from lead_radar.pipeline.budget import extract_budget
from lead_radar.pipeline.dedup import hamming, simhash, text_hash
from lead_radar.pipeline.prefilter import match, passes


def test_order_passes():
    ok, m = passes("Нужен телеграм-бот для записи клиентов в салон, бюджет 30 000 ₽", order_feed=False, chat=False)
    assert ok and "chatbot" in m.categories


def test_website_is_in_profile():
    ok, _ = passes("Требуется сделать сайт-каталог на Tilda с интеграцией amoCRM", order_feed=False, chat=False)
    assert ok


def test_self_promo_rejected():
    assert match("Меня зовут Иван, делаю ботов и сайты, моё портфолио по ссылке").rejected == "anti"


def test_ad_rejected_even_in_order_feed():
    ok, _ = passes("Бесплатный курс по нейросетям! Регистрируйся по ссылке, erid: 123", order_feed=True, chat=False)
    assert not ok


def test_off_profile_title_veto():
    text = "Графический дизайнер на маркетплейсы\nЖелательно умение работать с нейросетями"
    assert match(text).rejected == "veto"


def test_staff_vacancy_rejected():
    assert match("Python-разработчик в штат, оклад 200к, офис в Москве").rejected == "staff"


def test_chat_needs_need_marker():
    ok, _ = passes("Сегодня обновили интеграцию с CRM, всё летает", order_feed=False, chat=True)
    assert not ok
    ok, _ = passes("Подскажите, кто может сделать интеграцию сайта с CRM?", order_feed=False, chat=True)
    assert ok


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
