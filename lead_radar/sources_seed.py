"""Стартовый список источников.

Telegram-каналы — из work-parser (MIT, © 2026 pica105) и tg-lead-radar (MIT, © 2026 David
Tirayan). Оставлены русскоязычные каналы с проектной работой; англоязычные ленты, чисто
DevOps/PHP/Java-вакансии и украинский DOU убраны (регион — Россия и Беларусь).
Проверить живость и полезность каждого: панель → «Источники» и команда `lead-radar check`.
"""

# (адрес, название, лента заказов?)
TELEGRAM_CHANNELS: list[tuple[str, str, bool]] = [
    ("it_zakazy", "IT заказы", True),
    ("freelance_zakazy", "Фриланс заказы", True),
    ("freelance_dev_work", "Kwork: разработка и IT", True),
    ("fa_devolopers", "Заказы для разработчиков", True),
    ("job_programming_apps_chatgpt_n8n", "Заказы: приложения, ChatGPT, n8n", True),
    ("digitaltender", "DIGITAL Tender", True),
    ("freelancetaverna", "Фриланс Таверна", False),
    ("webfrl", "Web Freelance", True),
    ("Remoteit", "Remote IT", False),
    ("freelead", "Freelead", True),
    ("slavelancers", "Slavelancers", False),
    ("frilans", "Фриланс | Удалённая работа", False),
    ("job_developer", "Фриланс для разработчиков", True),
    ("search_techspec", "Ищу Техспец", True),
    ("search_zakaz", "Ищу Заказы", True),
    ("FreeVacanciesIT", "IT Фриланс | Вакансии", False),
    ("pixeltechspec", "Pixel | Заказы для техспецов", True),
    ("itfreelancers", "IT freelance and remote", False),
    ("kadrof_work", "Вакансии для фрилансеров", False),
    ("distantsiya", "Дистанция", False),
    ("zapwork", "Удалёнщики", False),
    ("workathomerus", "WorkAtHome", False),
    ("devjobs42", "Доработки42", True),
    ("frilanser_vacansii", "ФРИЛАНСЕР: удалённая работа", False),
    ("Koteyka_Freelancer", "Фриланс Котики", False),
]

# (вид, адрес, название, статус, лента заказов?)
EXCHANGES: list[tuple[str, str, str, str, bool]] = [
    # FL.ru: только нужные рубрики — меньше шума и вызовов модели
    ("fl", "https://www.fl.ru/rss/all.xml?category=5", "FL.ru: Программирование", "active", True),
    ("fl", "https://www.fl.ru/rss/all.xml?category=2", "FL.ru: Сайты", "active", True),
    ("fl", "https://www.fl.ru/rss/all.xml?category=31", "FL.ru: AI", "active", True),
    ("fl", "https://www.fl.ru/rss/all.xml?category=34", "FL.ru: Мессенджеры", "active", True),
    ("kwork", "41", "Kwork: Программирование и IT", "active", True),
    ("freelance_ru", "all", "Freelance.ru", "active", True),
    # Заказчики в основном из Украины — включить вручную, если нужно
    ("freelancehunt", "all", "Freelancehunt", "paused", True),
]

# Поиск по открытым постам ВКонтакте (нужен токен пользователя). Включаются вручную.
VK_SEARCHES: list[str] = [
    "нужен телеграм бот",
    "ищу разработчика сайта",
    "автоматизировать заявки crm",
    "нужен программист 1с интеграция",
    "чат-бот для бизнеса нужен",
]
