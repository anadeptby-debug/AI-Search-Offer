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
    ("freelead", "Freelead: бизнес-чат предпринимателей", False),  # это чат, не лента заказов
    ("slavelancers", "Slavelancers", False),
    ("frilans", "Фриланс | Удалённая работа", False),
    ("job_developer", "Фриланс для разработчиков", True),
    ("FreeVacanciesIT", "IT Фриланс | Вакансии", False),
    ("pixeltechspec", "Pixel | Заказы для техспецов", True),
    ("itfreelancers", "IT freelance and remote", False),
    ("distantsiya", "Дистанция", False),
    ("zapwork", "Удалёнщики", False),
    ("devjobs42", "Доработки42", True),
    ("frilanser_vacansii", "ФРИЛАНСЕР: удалённая работа", False),
    ("Koteyka_Freelancer", "Фриланс Котики", False),
    # добавлены 01.12.2026: профильные каналы и чаты с заказами
    ("zerocode_jobs", "Запили мне, зерокодер", True),
    ("vakansii_chatgpt", "AI / Вайбкодинг", False),
    ("ad_unions", "Ad-union", True),
    ("aivacancychannel", "ИИ Вакансии и заказы", True),
    ("program_job", "Работа для программиста", True),
    # B2B: агентства, интеграторы, субподряд (чаты — модель ищет в них задачи и партнёрства)
    ("digital_partners_chat", "Digital: партнёрства и подрядчики", False),
    ("IntegratoryCRM", "Интеграторы CRM", False),
    ("Itmankz", "IT биржа СНГ", False),  # регион не проверяется: ANY_REGION_SOURCES
    ("biznespartnery", "Поиск заказчиков и исполнителей", False),
    ("agencyboss", "Управление агентством", False),
    # добавлены 06.12.2026, проверены по t.me: живые группы, где заказчики ищут исполнителей
    ("profiwork", "Profiwork: заказчики и исполнители", False),
    ("freelance_birzha", "Фриланс биржа (чат)", False),
    ("freelance_rabota_chat", "Фриланс работа (чат)", False),
    ("tgjob", "Чат удалёнщиков Digital и IT", False),
    ("digitaltalks", "Чат DIGITAL Tender", False),
]

# Бизнес-чаты: здесь не заказы, а потенциальные клиенты — владельцы бизнеса спрашивают, как
# автоматизировать заявки, где найти подрядчика на сайт или бота. Модель отмечает такие посты
# как «потребность». Все — открытые группы, читаются аккаунтом (раз в TG_ACCOUNT_INTERVAL).
# Проверены 06.12.2026: в каждой от сотен до тысяч участников онлайн.
BUSINESS_CHATS: list[tuple[str, str]] = [
    ("bizneskontakti", "Бизнес Контакты: предприниматели"),
    ("biznes_chat", "Бизнес чат: предприниматели"),
    ("biznes_chat8", "Бизнес чат 8"),
    ("odp2021", "Общество деловых предпринимателей"),
    ("chat_kovalev", "Бизнес-чат Андрея Ковалева"),
    ("sprosiprobiznes", "Спроси про бизнес"),
    ("supbiz", "Разбор бизнес-проектов"),
    ("bphubspot", "Бизнес, сервисы и ПО для него"),
    ("rudolf_chat", "Системный бизнес: чат"),
    ("infobusinessrussia", "Инфобизнес: обмен опытом"),
    ("startupchat", "Стартапы, бизнес и технологии"),
    ("onpeak_chat", "OnPeak: нетворкинг"),
    ("biz_fakt_networking", "Biz-fakt: нетворкинг"),
    ("marketplace_pro", "Маркетплейсы PRO"),
    ("wildberries_pro", "Wildberries PRO"),
    ("ozon_pro", "Ozon PRO"),
    ("wb_wildberries", "Чат селлеров Wildberries"),
    ("wildberries_marketplace_chat", "Чат поставщиков Wildberries"),
    ("wb_ozon_marketplace", "Wildberries и Ozon: чат"),
    ("photosformp_chat", "Селлеры: вопросы"),
    ("avito_biznes", "Бизнес на Авито"),
    ("shopifypro", "Ecom Today: e-commerce"),
    ("resto_business", "Рестораторы и HoReCa"),
    ("vseprobeauty", "Бьюти-бизнес"),
    ("avto_rx", "Владельцы автобизнеса"),
]

# Мёртвые каналы (проверка 06.12.2026: последний пост от 2,5 месяцев до двух лет назад).
# Убраны из списка; если они есть в базе и активны — при запуске один раз ставятся на паузу.
DEAD_CHANNELS: list[str] = [
    "search_techspec", "search_zakaz", "kadrof_work", "workathomerus", "FreeFounders", "job_for_bots",
]

# Источникам, уже лежащим в базе, при запуске правится признак «лента заказов»
ORDER_FEED_FIXES: dict[str, bool] = {"freelead": False}

# В какие каналы и чаты вступить аккаунтом (команда `lead-radar join`, не больше 10 в сутки).
# Каналы радар читает и без вступления; вступление нужно для групп и чтобы видеть заказы в Telegram самому.
JOIN_RECOMMENDED: list[str] = [
    "zerocode_jobs", "slavelancers", "digitaltender",
    "vakansii_chatgpt", "ad_unions", "aivacancychannel", "freelancetaverna", "program_job", "FreeVacanciesIT",
    "job_developer", "digital_partners_chat", "IntegratoryCRM", "Itmankz", "biznespartnery", "agencyboss",
    "profiwork", "freelance_birzha", "freelance_rabota_chat", "tgjob", "bizneskontakti", "biznes_chat",
    "bphubspot", "marketplace_pro", "sprosiprobiznes", "startupchat",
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

# Поиск по открытым постам ВКонтакте (newsfeed.search, нужен токен пользователя VK_TOKEN).
# Без токена источники стоят на паузе. Формулировки — как пишет заказчик, а не исполнитель.
VK_SEARCHES: list[str] = [
    "нужен телеграм бот",
    "ищу разработчика сайта",
    "автоматизировать заявки crm",
    "нужен программист 1с интеграция",
    "чат-бот для бизнеса нужен",
    "нужен сайт для бизнеса",
    "ищу программиста",
    "посоветуйте разработчика",
    "кто делает сайты",
    "кто делает ботов",
    "нужен парсер",
    "настроить amocrm",
    "интеграция битрикс24",
    "нужно мобильное приложение",
    "ищу подрядчика разработка",
    "бот для записи клиентов",
    "нужен интернет-магазин",
    "доработать сайт",
    "внедрить нейросеть в бизнес",
    "автоматизация бизнес-процессов нужна",
]
