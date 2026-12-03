"""Настройки проекта: один файл на все сервисы.

Значения берутся из переменных окружения и из файла `.env` в корне проекта. Файл `.env` читает только
этот код; людям и ролям открывать его нельзя — там ключ человека. Ключи хранятся как SecretStr и не
печатаются ни в журнал, ни в вывод.

В тестах (`HW_TESTING=1`, ставит корневой conftest.py) файл `.env` не читается, а провайдер модели —
заглушка: случайный тест не должен потратить деньги человека. Настоящую модель в тестах включает только
`HW_LIVE_LLM=1` — это право тестировщика по задаче от прораба.
"""

from __future__ import annotations

import os
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from apps.common.clock import Clock, FixedClock, SystemClock

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"

LlmProviderName = Literal["auto", "stub", "claude", "gigachat", "openai_compat"]

# Профили запуска, которым разрешена настоящая модель: start.bat человека и режим «попробуйте сами».
LIVE_PROFILES: tuple[str, ...] = ("demo", "public")
PUBLIC_PROFILE = "public"
PASSWORD_MIN = 8  # короче восьми знаков пароль не принимается: вход закрыт

# Служебный ключ банка для тестов. Действует только в режиме тестов (load_settings при HW_TESTING=1):
# вне тестов значения по умолчанию у ключа нет.
TEST_SERVICE_KEY = "test-only-service-key"  # noqa: S105 — это не секрет, а метка тестового стенда

# Смещения портов от HW_PORT_BASE. База человека — 8100 (start.bat), базы ролей — в CLAUDE.md.
# Интерфейс у человека живёт на 5173, у ролей — на базе + 5. Админ-панель — тот же адрес, путь /admin/.
PORT_BANK_A = 0
PORT_AGENT = 1
PORT_BANK_B = 2
PORT_REGISTRY = 3
PORT_BANK_TZ = 4  # имитация API организаторов (банк из ТЗ)
PORT_WEB = 5

# Префиксы, по которым браузер ходит к сервисам через адрес интерфейса. Прокси срезает префикс.
WEB_PREFIX_BANK = "/bank/api"
WEB_PREFIX_AGENT = "/agent/api"
WEB_PREFIX_BANK_B = "/bank-b/api"
WEB_PREFIX_BANK_TZ = "/bank-tz/api"
WEB_PREFIX_REGISTRY = "/registry/api"

# Цены на 28.11.2026, USD за миллион токенов: (вход, выход).
LLM_PRICES_USD_PER_MTOK: dict[str, tuple[Decimal, Decimal]] = {
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": (Decimal("2"), Decimal("10")),
}
# Модели, которые разрешено вызывать продукту. Другие не трогаем (CLAUDE.md).
ALLOWED_CLAUDE_MODELS: tuple[str, ...] = tuple(LLM_PRICES_USD_PER_MTOK)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8-sig",
        extra="ignore",
        case_sensitive=False,
    )

    # --- имя продукта и банка: единственное место, где они заданы ---------------------------------
    product_name: str = Field(default="Помощник", validation_alias="PRODUCT_NAME")
    bank_name: str = Field(default="Банк Вежа", validation_alias="BANK_NAME")
    bank_b_name: str = Field(default="Банк Брама", validation_alias="BANK_B_NAME")

    # --- порты и данные ---------------------------------------------------------------------------
    port_base: int = Field(default=8100, validation_alias="HW_PORT_BASE")
    host: str = Field(default="127.0.0.1", validation_alias="HW_HOST")
    data_dir_raw: str = Field(default="data/demo", validation_alias="HW_DATA_DIR")
    # Чей это запуск. «demo» ставит только start.bat человека, «public» — режим «попробуйте сами»;
    # у ролей — имя роли. По умолчанию «dev»: случайный процесс без профиля настоящую модель не вызовет.
    profile: str = Field(default="dev", validation_alias="HW_PROFILE")
    web_url_raw: str | None = Field(default=None, validation_alias="HW_WEB_URL")
    agent_url_raw: str | None = Field(default=None, validation_alias="HW_AGENT_URL")

    # --- модель -----------------------------------------------------------------------------------
    llm_provider: LlmProviderName = Field(default="auto", validation_alias="AGENT_LLM_PROVIDER")
    claude_api_key: SecretStr | None = Field(default=None, validation_alias="AGENT_CLAUDE_API_KEY")
    gigachat_auth_key: SecretStr | None = Field(default=None, validation_alias="AGENT_GIGACHAT_AUTH_KEY")
    openai_compat_url: str | None = Field(default=None, validation_alias="AGENT_OPENAI_COMPAT_URL")
    openai_compat_model: str | None = Field(default=None, validation_alias="AGENT_OPENAI_COMPAT_MODEL")
    openai_compat_key: SecretStr | None = Field(default=None, validation_alias="AGENT_OPENAI_COMPAT_KEY")
    # рассуждения модели перед ответом (Qwen3/3.5 в Ollama думают по умолчанию): «none» — отвечать сразу, без них;
    # пусто — поле в запрос не идёт (сервер решает сам)
    openai_compat_reasoning: str | None = Field(default=None, validation_alias="AGENT_OPENAI_COMPAT_REASONING")
    gigachat_model: str = Field(default="GigaChat", validation_alias="AGENT_GIGACHAT_MODEL")
    gigachat_scope: str = Field(default="GIGACHAT_API_PERS", validation_alias="AGENT_GIGACHAT_SCOPE")
    # путь к файлу сертификата, которого требует GigaChat; проверка сертификата не отключается
    gigachat_ca_bundle: str | None = Field(default=None, validation_alias="AGENT_GIGACHAT_CA_BUNDLE")
    llm_model: str = Field(default="claude-haiku-5-5", validation_alias="AGENT_LLM_MODEL")
    llm_budget_usd: Decimal = Field(default=Decimal("15"), validation_alias="AGENT_LLM_BUDGET_USD")
    # Запасная модель: основная не ответила (перегружена, сбой связи, не уложилась) — та же реплика уходит ей.
    # Пусто — запасной нет (запись человека 02.12 11:45: основная — Sonnet, Haiku — запасной).
    llm_fallback_model: str = Field(default="claude-haiku-5-5", validation_alias="AGENT_LLM_FALLBACK_MODEL")
    # Потолок расхода на модель за всё время (счёт с первой записи на томе), поверх суточного. Выбран — отвечают
    # правила. Пусто — без потолка (дома и в тестах).
    llm_total_usd: Decimal | None = Field(default=None, validation_alias="AGENT_LLM_TOTAL_USD")
    # Отбор операций чтения под реплику (пункт 8.6): короче подсказка модели. Включается по итогам прогона «до и после».
    tool_selection: bool = Field(default=False, validation_alias="AGENT_TOOL_SELECTION")
    llm_timeout_s: float = Field(default=30.0, validation_alias="AGENT_LLM_TIMEOUT_S")
    # Чтение: к этой секунде от начала хода ответ уже на экране. Данные получены, а текст модели не успевает —
    # показываем итог, собранный кодом из тех же данных. 0 — не ограничивать. Было 3,6 с (docs/13, «чтение — до 4
    # секунд»): на экзамене 200 фраз в 7–9 ответах текст модели не успевал, и вместо ответа на вопрос шёл шаблон. Запись
    # человека 02.12 11:45: ответ — на заданный вопрос, «убери лимиты»; обычный ответ 4–8 с команду устраивает.
    read_deadline_s: float = Field(default=12.0, validation_alias="AGENT_READ_DEADLINE_S")
    stub_mode: Literal["rules", "replay"] = Field(default="rules", validation_alias="AGENT_STUB_MODE")
    # Режим модели для показа (docs/14, раздел 2): live — как настроено; record — настоящая модель, каждый её ответ
    # записывается в demo/replay/; replay — модель не вызывается и сеть не нужна: записанные ответы по смыслу,
    # незнакомый запрос — встроенные правила
    llm_mode: Literal["live", "record", "replay"] = Field(default="live", validation_alias="AGENT_LLM_MODE")

    # --- банк -------------------------------------------------------------------------------------
    bank_adapter: Literal["a", "b", "memory"] = Field(default="a", validation_alias="AGENT_BANK_ADAPTER")
    bank_url_raw: str | None = Field(
        default=None, validation_alias=AliasChoices("AGENT_BANK_URL", "HW_BANK_URL", "HW_BANK_A_URL")
    )
    bank_b_url_raw: str | None = Field(default=None, validation_alias=AliasChoices("AGENT_BANK_B_URL", "HW_BANK_B_URL"))
    # Банк из ТЗ хакатона: имитация API организаторов на их данных (work/tz/TZ-ANALYSIS.md)
    bank_tz_name: str = Field(default="Учебный банк", validation_alias="BANK_TZ_NAME")
    bank_tz_url_raw: str | None = Field(
        default=None, validation_alias=AliasChoices("AGENT_BANK_TZ_URL", "HW_BANK_TZ_URL")
    )
    # Данные банка из ТЗ нельзя отправлять во внешнюю модель и внешние сервисы без разрешения организаторов
    # (ТЗ, раздел 5). Включает только человек после слова «разрешили»; по умолчанию и в коде — выключено.
    # Файлы организаторов. Нет файлов (сервер сайта) — банка из ТЗ в этом запуске нет. HW_BANK_TZ=0 выключает явно.
    # Набор данных: `work/tz/data` — файлы организаторов как есть; `work/tz/data-v2` — свой набор по их мотивам
    # (scripts/tz_make_data.py; разрешено 01.12). Не задано — свой набор, если он есть; в тестах — файлы организаторов.
    tz_data_dir_raw: str = Field(default="", validation_alias="HW_TZ_DATA_DIR")
    bank_tz: bool | None = Field(default=None, validation_alias="HW_BANK_TZ")
    tz_cloud_model: bool = Field(default=False, validation_alias="HW_TZ_CLOUD_MODEL")
    # Просьбы банка из ТЗ разбирает код (apps/agent/core/tz_route.py). 0 — операции выбирает модель сама: так меряют
    # другую модель (scripts/tz_round.py); объяснение «почему» и ответы «да»/«нет» остаются за кодом.
    tz_route: bool = Field(default=True, validation_alias="HW_TZ_ROUTE")
    tz_telegram: bool = Field(default=False, validation_alias="HW_TZ_TELEGRAM")
    registry_url_raw: str | None = Field(
        default=None, validation_alias=AliasChoices("AGENT_REGISTRY_URL", "HW_REGISTRY_URL")
    )
    # Служебный ключ имитаций банка для /_service/* (сброс, пульт сбоев, фикстуры, часы). Значения по умолчанию
    # нет намеренно: ключ не задан — служебные точки закрыты (404). Ключ на каждый запуск создаёт scripts/dev.py
    # и передаёт банку, сбросу и прокси; до браузера ключ не доходит. В тестах ключ задаётся явно.
    bank_service_key: SecretStr | None = Field(default=None, validation_alias="HW_BANK_SERVICE_KEY")
    # Пульт сбоев в интерфейсе: прокси пересылает /_service/* и подставляет ключ, только если включено.
    # В режиме «попробуйте сами» выключено.
    demo_console: bool = Field(default=False, validation_alias="HW_DEMO_CONSOLE")
    # Ключ шифрования данных при хранении (AES-256-GCM, apps/common/crypto.py). На сервере сайта обязателен.
    data_key: SecretStr | None = Field(default=None, validation_alias="HW_DATA_KEY")

    # Пульт банка (docs/20): /v1/admin и страница /admin. На сайте по ссылке он есть, только если заданы пароли
    # сотрудников, и вход — только по паролю; без паролей пульта там нет.
    admin_console: bool = Field(default=True, validation_alias="HW_ADMIN")

    # --- сайт по ссылке (docs/21, часть 1) ---------------------------------------------------------
    # Публичный режим: вход гостем без пароля, готовые клиенты и сотрудники — по паролю. Дома выключен.
    public: bool = Field(default=False, validation_alias="HW_PUBLIC")
    # Пароли — только из окружения сервера. Не задан — этот вход закрыт.
    password_client: SecretStr | None = Field(default=None, validation_alias="HW_PASSWORD_CLIENT")
    password_operator: SecretStr | None = Field(default=None, validation_alias="HW_PASSWORD_OPERATOR")
    password_analyst: SecretStr | None = Field(default=None, validation_alias="HW_PASSWORD_ANALYST")
    password_security: SecretStr | None = Field(default=None, validation_alias="HW_PASSWORD_SECURITY")
    password_admin: SecretStr | None = Field(default=None, validation_alias="HW_PASSWORD_ADMIN")
    # Пульт банка на сайте без пароля — как дома: выбрал роль → вошёл (слово человека 02.12). Вход клиентов и гостей
    # не меняется; «четыре глаза» остаются — вторая роль тоже входит кнопкой.
    staff_no_password: bool = Field(default=False, validation_alias="HW_STAFF_NO_PASSWORD")
    # Открыт ли вход гостям, пока его не переключили в пульте («Клиенты» → «Гости сайта»). Кнопка пульта главнее.
    guests_open: bool = Field(default=False, validation_alias="HW_GUESTS_OPEN")
    # Пределы гостей
    guests_max: int = Field(default=150, ge=0, le=500, validation_alias="HW_GUESTS_MAX")
    guest_ttl_h: int = Field(default=24, ge=1, le=240, validation_alias="HW_GUEST_TTL_H")
    guest_messages: int = Field(default=60, ge=0, validation_alias="HW_GUEST_MESSAGES")
    guest_gap_s: float = Field(default=2.0, ge=0, validation_alias="HW_GUEST_GAP_S")
    guest_max_len: int = Field(default=1000, ge=1, validation_alias="HW_GUEST_MAX_LEN")
    # Предел сообщения на сайте по ссылке — тот же, что у раздачи сайта (scripts/serve.py)
    public_max_message: int = Field(default=1000, ge=1, validation_alias="HW_PUBLIC_MAX_MESSAGE")
    guest_files: int = Field(default=5, ge=0, validation_alias="HW_GUEST_FILES")
    guest_file_mb: int = Field(default=5, ge=1, validation_alias="HW_GUEST_FILE_MB")
    # Свой суточный потолок расхода модели на всех гостей, сверх общего предохранителя; выбран — отвечают правила.
    guest_budget_usd: Decimal = Field(default=Decimal("5"), ge=0, validation_alias="HW_GUEST_BUDGET_USD")

    # --- каналы (этап 4) --------------------------------------------------------------------------
    # Токен Telegram-бота. Нет токена — бот не запускается; в журнал и вывод токен не попадает.
    telegram_token: SecretStr | None = Field(default=None, validation_alias="HW_TELEGRAM_TOKEN")
    # Кто опрашивает бота. Опрашивать его может только одно место: на сайте по ссылке — сервер, дома бот включается
    # явно (HW_TELEGRAM_BOT=1 или start.bat --bot / --stand). Не задано — как решает режим.
    telegram_bot: bool | None = Field(default=None, validation_alias="HW_TELEGRAM_BOT")
    # Помощник пишет первым в Telegram (docs/20, часть 2, п. 3). Не задано — включено там, где опрашивается бот.
    notify: bool | None = Field(default=None, validation_alias="HW_NOTIFY")
    # Стенд для жюри (docs/15, раздел 1): участники входят по QR в бот, у каждого свой учебный ИП. Включается явно.
    stand: bool = Field(default=False, validation_alias="HW_STAND")
    stand_max_participants: int = Field(default=30, ge=1, le=200, validation_alias="HW_STAND_MAX_PARTICIPANTS")
    # Свой потолок расхода стенда за запуск, сверх суточного предохранителя; выбран — стенд отвечает правилами.
    stand_budget_usd: Decimal = Field(default=Decimal("3"), ge=0, validation_alias="HW_STAND_BUDGET_USD")
    # Пропуск «чтение и черновики», с которым MCP-сервер ходит в помощника от имени вошедшего клиента.
    # Пропуска подписи и телефона у каналов нет и быть не может.
    mcp_access_token: SecretStr | None = Field(default=None, validation_alias="HW_MCP_ACCESS_TOKEN")
    # Шаг обработки подписанного документа: SIGNED → ACCEPTED → EXECUTED, чтобы путь был виден на экране.
    bank_processing_delay_ms: int = Field(default=1500, validation_alias="HW_BANK_PROCESSING_DELAY_MS")
    # Остановленное время для сквозных тестов между процессами: 2026-12-01T10:00:00+03:00. Пусто — настоящее.
    frozen_now: str | None = Field(default=None, validation_alias="HW_FROZEN_NOW")
    bank_read_timeout_s: float = Field(default=5.0, validation_alias="AGENT_BANK_READ_TIMEOUT_S")
    bank_write_timeout_s: float = Field(default=10.0, validation_alias="AGENT_BANK_WRITE_TIMEOUT_S")

    # --- цикл помощника и политики ----------------------------------------------------------------
    max_steps: int = Field(default=8, validation_alias="AGENT_MAX_STEPS")
    max_llm_calls: int = Field(default=6, validation_alias="AGENT_MAX_LLM_CALLS")
    request_timeout_s: float = Field(default=60.0, validation_alias="AGENT_REQUEST_TIMEOUT_S")
    policy_unusual_factor: Decimal = Field(default=Decimal("3"), validation_alias="AGENT_POLICY_UNUSUAL_FACTOR")
    # Антимошенник (docs/15, раздел 5): пауза перед подписью при уровне «стоп», секунд. Учебное значение
    fraud_pause_s: int = Field(default=60, ge=0, le=86_400, validation_alias="HW_FRAUD_PAUSE_S")
    policy_duplicate_days: int = Field(default=30, validation_alias="AGENT_POLICY_DUPLICATE_DAYS")
    # Выключатель помощника (BACKLOG 2.18): 0 — сервис стартует с отключённым помощником. На ходу его
    # переключает служебная точка сервиса помощника /_service/assistant (по служебному ключу).
    assistant_enabled: bool = Field(default=True, validation_alias="AGENT_ASSISTANT_ENABLED")

    @field_validator("public", "guests_open", "stand", "telegram_bot", "notify", "bank_tz", mode="before")
    @classmethod
    def _empty_is_default(cls, value: object, info: ValidationInfo) -> object:
        """Пустая строка в настройках — «не задано», а не ошибка запуска."""
        if isinstance(value, str) and not value.strip():
            return None if info.field_name in ("telegram_bot", "notify", "bank_tz") else False
        return value

    # --- производные ------------------------------------------------------------------------------
    def port(self, offset: int) -> int:
        return self.port_base + offset

    def url(self, offset: int) -> str:
        return f"http://{self.host}:{self.port(offset)}"

    @property
    def agent_url(self) -> str:
        return (self.agent_url_raw or self.url(PORT_AGENT)).rstrip("/")

    @property
    def web_url(self) -> str:
        """Адрес интерфейса — для ссылок на карточку подписи из каналов без подписи."""
        return (self.web_url_raw or "http://localhost:5173").rstrip("/")

    def card_url(self, document_id: str) -> str:
        return f"{self.web_url}/documents/{document_id}"

    @property
    def bank_url(self) -> str:
        return (self.bank_url_raw or self.url(PORT_BANK_A)).rstrip("/")

    @property
    def bank_b_url(self) -> str:
        return (self.bank_b_url_raw or self.url(PORT_BANK_B)).rstrip("/")

    @property
    def bank_tz_url(self) -> str:
        return (self.bank_tz_url_raw or self.url(PORT_BANK_TZ)).rstrip("/")

    @property
    def tz_data_dir(self) -> Path:
        if not self.tz_data_dir_raw.strip():
            own = ROOT / TZ_DATA_OWN
            return own if (own / "clients.json").is_file() and not is_testing() else ROOT / TZ_DATA_ORIGINAL
        path = Path(self.tz_data_dir_raw.strip())
        return path if path.is_absolute() else ROOT / path

    @property
    def bank_tz_on(self) -> bool:
        """Подключён ли банк из ТЗ: есть файлы организаторов и запуск не публичный. Явная настройка главнее.
        В тестах сам не подключается (стенд подключает его явно): иначе итог зависел бы от того, лежат ли на этом
        компьютере файлы организаторов."""
        have = (self.tz_data_dir / "clients.json").is_file()
        if self.bank_tz is not None:
            return self.bank_tz and have
        return have and not self.is_public and not is_testing()

    @property
    def registry_url(self) -> str:
        return (self.registry_url_raw or self.url(PORT_REGISTRY)).rstrip("/")

    @property
    def data_dir(self) -> Path:
        """Каталог данных времени выполнения. Относительный путь считается от корня проекта."""
        path = Path(self.data_dir_raw)
        return path if path.is_absolute() else ROOT / path

    def service_data_dir(self, service: str) -> Path:
        """Каталог данных одного сервиса: HW_DATA_DIR/<сервис>/. Создаётся при обращении."""
        path = self.data_dir / service
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def is_public(self) -> bool:
        """Сайт по ссылке или «попробуйте сами»: чужие люди в одном запуске, служебное закрыто."""
        return self.public or self.profile == PUBLIC_PROFILE

    @property
    def telegram_bot_on(self) -> bool:
        """Опрашивает ли этот запуск бота: явная настройка, иначе — только сервер сайта."""
        return self.public if self.telegram_bot is None else self.telegram_bot

    def password(self, who: str) -> str | None:
        """Пароль входа: client, operator, analyst, security, admin. Не задан или короче восьми знаков — None."""
        secret: SecretStr | None = getattr(self, f"password_{who}", None)
        value = secret.get_secret_value().strip() if secret else ""
        return value if len(value) >= PASSWORD_MIN else None

    @property
    def staff_password_needed(self) -> bool:
        """Нужен ли сотруднику пароль: на сайте — да, если не включено HW_STAFF_NO_PASSWORD; дома — нет."""
        return self.is_public and not self.staff_no_password

    @property
    def has_staff_passwords(self) -> bool:
        return any(self.password(role) for role in ("operator", "analyst", "security", "admin"))

    @property
    def has_claude_key(self) -> bool:
        key = self.claude_api_key
        return bool(key and key.get_secret_value().strip())

    @property
    def service_key(self) -> str | None:
        """Служебный ключ банка строкой или None, если не задан. None означает: служебные точки закрыты."""
        key = self.bank_service_key
        value = key.get_secret_value().strip() if key else ""
        return value or None

    def make_clock(self) -> Clock:
        """Часы процесса: остановленные, если задано HW_FROZEN_NOW, иначе настоящие."""
        return FixedClock(self.frozen_now) if self.frozen_now else SystemClock()

    @property
    def live_llm_allowed(self) -> bool:
        """Можно ли этому процессу тратить деньги на настоящую модель.

        Да — только в запуске человека (профиль demo или public) или при явном HW_LIVE_LLM=1: это контрольные
        прогоны tester по задаче от lead. Любой другой процесс — сценарии, проверки, запуск роли — работает
        на заглушке, даже если в .env лежит рабочий ключ.
        """
        return self.profile in LIVE_PROFILES or is_live_llm_allowed()

    @property
    def effective_llm_provider(self) -> Literal["stub", "claude", "gigachat", "openai_compat"]:
        """auto: есть ключ Claude и запуску разрешена настоящая модель — работает Claude, иначе заглушка."""
        if self.llm_provider == "stub":
            return "stub"
        if not self.live_llm_allowed:
            return "stub"
        if self.llm_provider == "auto":
            return "claude" if self.has_claude_key else "stub"
        if self.llm_provider == "claude" and not self.has_claude_key:
            return "stub"
        return self.llm_provider


# Сколько клиент держит простаивающее соединение с соседним сервисом. Меньше, чем сервис (uvicorn — 5 секунд): иначе
# запрос уходит в соединение, которое на той стороне уже закрыли, и банк «не отвечает» на ровном месте (круг 3, С18).
IDLE_CONNECTION_S = 2.0
TZ_DATA_ORIGINAL = "work/tz/data"  # файлы организаторов
TZ_DATA_OWN = "work/tz/data-v2"  # свой набор по их мотивам


def is_testing() -> bool:
    return os.environ.get("HW_TESTING") == "1"


def is_live_llm_allowed() -> bool:
    return os.environ.get("HW_LIVE_LLM") == "1"


def load_settings(**overrides: object) -> Settings:
    """Собрать настройки заново. В тестах `.env` не читается и модель — заглушка."""
    if is_testing() and not is_live_llm_allowed():
        values: dict[str, object] = {"AGENT_LLM_PROVIDER": "stub", "AGENT_CLAUDE_API_KEY": None}
        if not os.environ.get("HW_BANK_SERVICE_KEY"):
            values["HW_BANK_SERVICE_KEY"] = TEST_SERVICE_KEY
        values.update(overrides)
        return Settings(_env_file=None, **values)  # type: ignore[arg-type]
    return Settings(**overrides)  # type: ignore[arg-type]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Настройки процесса. Кэшируются: `.env` читается один раз."""
    return load_settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
