from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- база ---
    database_url: str = "sqlite+aiosqlite:///./data/lead_radar.db"

    # --- Telegram: чтение через свой аккаунт (my.telegram.org) ---
    tg_api_id: int = 0
    tg_api_hash: str = ""
    tg_session_path: str = "data/reader"
    # аккаунт один и для чтения, и для откликов: группы через него — не чаще раза в N секунд
    tg_account_interval: int = 300

    # --- Telegram: бот для уведомлений (@BotFather) ---
    bot_token: str = ""
    notify_chat_id: int = 0

    # --- ВКонтакте (сервисный ключ приложения или токен пользователя) ---
    vk_token: str = ""

    # --- модель ---
    # openrouter: ключ в OPENROUTER_API_KEY; anthropic: напрямую, ключ в ANTHROPIC_API_KEY
    llm_enabled: bool = True
    llm_provider: str = "openrouter"
    openrouter_api_key: str = ""
    llm_model: str = "anthropic/claude-haiku-5.5"  # для provider=anthropic: claude-haiku-5-5
    llm_effort: str = "low"
    llm_fallbacks: bool = True  # только для provider=anthropic
    # модель для черновиков откликов (вызывается по кнопке, поэтому можно сильнее и дороже)
    reply_model: str = "anthropic/claude-opus-5.5"  # для provider=anthropic: claude-opus-5-5
    reply_voice: str = "solo"  # solo (от себя) | team (от команды) | auto (по бюджету)
    # ссылка на портфолио в конце отклика (в Telegram и ВКонтакте; на биржах ссылки запрещены)
    portfolio_url: str = "https://t.me/portfoliomatvei_bot/portfolio"
    reply_solo_max_budget: int = 30000  # в рублях: дешевле — отклик от себя, дороже — от команды
    # отправка отклика заказчику в Telegram по кнопке: не больше N за сутки (защита аккаунта)
    send_daily_limit: int = 20
    llm_daily_limit: int = 1500  # не больше стольких вызовов классификатора в сутки

    # --- отбор ---
    allowed_regions: str = "RU,BY,unknown"
    # источники, где регион не проверяется (например, биржа СНГ): адреса через запятую
    any_region_sources: str = "Itmankz"
    notify_min_score: int = 55
    notify_potential_needs: bool = True
    # уведомлять только о свежих заказах: опубликованных не раньше чем N часов назад (0 — без ограничения)
    notify_max_age_hours: int = 6
    dedup_window_days: int = 10
    # защита от приманок агрегаторов: больше N разных заказов за неделю от одного автора — не заказчик
    # (0 — проверка выключена)
    bait_author_max_leads: int = 3

    # --- веб-панель ---
    admin_password: str = ""
    secret_key: str = "change-me"
    web_host: str = "0.0.0.0"
    web_port: int = 8000
    public_url: str = ""  # адрес панели для ссылок в уведомлениях, например https://radar.example.com

    # --- расписание (секунды) ---
    poll_telegram: int = 120
    # ВКонтакте: newsfeed.search — около 1000 вызовов в сутки на токен; 20 запросов раз в 40 мин ≈ 720
    poll_vk: int = 2400
    # найденные автопоиском хорошие каналы и бизнес-чаты подключать сразу (иначе — «кандидаты» в панели)
    discovery_auto_activate: bool = True

    # --- профиль исполнителя: от него зависят фильтр и оценки ---
    profile_text: str = (
        "Команда Anadept берёт любые IT-задачи на проект или разово: программирование и разработка "
        "на любом стеке, сайты и интернет-магазины (с нуля, на конструкторах и CMS, доработка), "
        "веб-сервисы и личные кабинеты, мобильные и десктопные приложения, Telegram-, WhatsApp- "
        "и чат-боты, ИИ-решения, нейросети и AI-агенты, автоматизация бизнес-процессов (в том числе "
        "no-code: n8n, Make), интеграции (CRM, 1С, Битрикс24, amoCRM, платёжные системы, API), "
        "парсинг, базы данных, аналитика и дашборды, серверы, хостинг и DevOps, тестирование, "
        "доработка и починка чужого кода, техподдержка. "
        "Не берём задачи совсем без технической работы: дизайн без разработки, SMM, тексты, монтаж "
        "видео, продажи, ручной ввод данных, работу в штат."
    )

    def any_region(self, address: str) -> bool:
        return address.lower().lstrip("@") in {a.strip().lower().lstrip("@") for a in self.any_region_sources.split(",") if a.strip()}

    def regions(self) -> set[str]:
        return {r.strip() for r in self.allowed_regions.split(",") if r.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
