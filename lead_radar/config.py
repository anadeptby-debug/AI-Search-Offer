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

    # --- Telegram: бот для уведомлений (@BotFather) ---
    bot_token: str = ""
    notify_chat_id: int = 0

    # --- ВКонтакте (сервисный ключ приложения или токен пользователя) ---
    vk_token: str = ""

    # --- Claude API (ключ берётся из ANTHROPIC_API_KEY) ---
    llm_enabled: bool = True
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "low"
    llm_fallbacks: bool = True
    llm_daily_limit: int = 1500  # не больше стольких вызовов классификатора в сутки

    # --- отбор ---
    allowed_regions: str = "RU,BY,unknown"
    notify_min_score: int = 55
    notify_potential_needs: bool = True
    dedup_window_days: int = 10

    # --- веб-панель ---
    admin_password: str = ""
    secret_key: str = "change-me"
    web_host: str = "0.0.0.0"
    web_port: int = 8000
    public_url: str = ""  # адрес панели для ссылок в уведомлениях, например https://radar.example.com

    # --- расписание (секунды) ---
    poll_telegram: int = 300
    poll_exchanges: int = 600
    poll_vk: int = 900

    # --- профиль исполнителя: от него зависят фильтр и оценки ---
    profile_text: str = (
        "Команда Anadept: разработка сайтов и веб-сервисов, мобильных и веб-приложений, "
        "Telegram-боты и чат-боты, ИИ-решения и AI-агенты, автоматизация бизнес-процессов, "
        "интеграции (CRM, 1С, Google Sheets, API), парсинг и аналитика данных, доработка "
        "и починка чужого кода. Не берём: дизайн без разработки, SMM, тексты, монтаж, "
        "продажи, ручной ввод данных, работу в штат."
    )

    def regions(self) -> set[str]:
        return {r.strip() for r in self.allowed_regions.split(",") if r.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
