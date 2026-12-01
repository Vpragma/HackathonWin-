"""Строка запуска сайта говорит, какие секреты на месте, и не печатает ни одного значения."""

from __future__ import annotations

import pytest

from apps.common import settings
from apps.site.__main__ import PASSWORD_MIN, SECRET_NAMES, clean_secret, prepare_env, secret_state

KEY = "sk-" + "ant-" + "z" * 30
TOKEN = "1234567890:" + "Q" * 35


@pytest.mark.security
@pytest.mark.parametrize("name", SECRET_NAMES)
def test_state_says_nothing_about_value(name):
    value = {"AGENT_CLAUDE_API_KEY": KEY, "HW_TELEGRAM_TOKEN": TOKEN}.get(name, "очень-секретное-значение")
    said = secret_state(name, {name: value})
    assert said == "есть" and value[:6] not in said


def test_states():
    assert secret_state("HW_PASSWORD_CLIENT", {}) == "нет"
    assert secret_state("HW_PASSWORD_CLIENT", {"HW_PASSWORD_CLIENT": "  "}) == "пусто"
    assert secret_state("HW_PASSWORD_CLIENT", {"HW_PASSWORD_CLIENT": "1234"}) == "короче 8 знаков"
    assert secret_state("HW_PASSWORD_CLIENT", {"HW_PASSWORD_CLIENT": "${{shared.X}}"}) == "ссылка не подставлена"
    said = secret_state("AGENT_CLAUDE_API_KEY", {"AGENT_CLAUDE_API_KEY": "какой-то текст"})
    assert said.startswith("не того вида (пробелы внутри, не латинские буквы") and "текст" not in said
    assert PASSWORD_MIN == settings.PASSWORD_MIN


PASTED = (
    KEY,
    f"  {KEY}\n",
    f'"{KEY}"',
    f"AGENT_CLAUDE_API_KEY={KEY}",
    f"AGENT_CLAUDE_API_KEY = '{KEY}'",
    f"{KEY}  ← как в .env",
)


@pytest.mark.parametrize("raw", PASTED)
def test_traces_of_pasting_do_not_matter(raw):
    assert clean_secret("AGENT_CLAUDE_API_KEY", raw) == KEY


def test_password_is_kept_as_typed():
    assert clean_secret("HW_PASSWORD_ADMIN", " пароль с пробелом= и знаком! ") == "пароль с пробелом= и знаком!"
    assert clean_secret("HW_TELEGRAM_TOKEN", f"HW_TELEGRAM_TOKEN={TOKEN}") == TOKEN


def test_two_different_keys_are_not_guessed():
    raw = f"{KEY} и {KEY[:-1]}x"
    assert clean_secret("AGENT_CLAUDE_API_KEY", raw) == raw


@pytest.mark.security
def test_service_key_is_new_every_start_and_console_is_off():
    one: dict[str, str] = {"HW_BANK_SERVICE_KEY": "задан снаружи", "HW_DEMO_CONSOLE": "1", "HW_HOST": "0.0.0.0"}  # noqa: S104
    two: dict[str, str] = {}
    prepare_env(one)
    prepare_env(two)
    assert one["HW_BANK_SERVICE_KEY"] != two["HW_BANK_SERVICE_KEY"] and len(one["HW_BANK_SERVICE_KEY"]) > 30
    assert one["HW_DEMO_CONSOLE"] == "0" and one["HW_HOST"] == "127.0.0.1" and one["HW_PUBLIC"] == "1"


def test_address_and_data_come_from_the_host():
    env = {"RAILWAY_PUBLIC_DOMAIN": "example.test", "RAILWAY_VOLUME_MOUNT_PATH": "/data"}
    prepare_env(env)
    assert env["HW_WEB_URL"] == "https://example.test" and env["HW_DATA_DIR"] == "/data"


def test_services_keep_idle_connections_longer_than_the_proxy(monkeypatch):
    """502 на ровном месте (круг 3, С18): сервис закрывал простаивающее соединение, когда прокси слал в него запрос.

    Срок у httpx по умолчанию — 5 секунд, у uvicorn — тоже 5. Сервисы сайта держат соединение дольше."""
    import httpx
    import uvicorn

    from apps.common.settings import IDLE_CONNECTION_S
    from apps.site import __main__ as site

    seen: dict[str, object] = {}

    class Config:
        def __init__(self, app, **kw):
            seen.update(kw)

    class Server:
        def __init__(self, config):
            pass

        def run(self):
            pass

    monkeypatch.setattr(uvicorn, "Config", Config)
    monkeypatch.setattr(uvicorn, "Server", Server)
    site.serve_in_thread(object(), 1, "проба").join()
    assert seen["timeout_keep_alive"] == site.SERVICE_KEEPALIVE_S >= 60 > httpx.Limits().keepalive_expiry
    assert seen["host"] == "127.0.0.1"
    assert IDLE_CONNECTION_S < 5  # свои клиенты бросают простаивающее соединение раньше, чем сервис из dev.py


def test_clients_of_the_assistant_drop_idle_connections_first():
    from apps.agent.admin.bank import BankServicePoint
    from apps.agent.gateway.factory import BankConnector
    from apps.agent.gateway.payee_registry import HttpPayeeRegistry

    connector = BankConnector(settings.load_settings(AGENT_BANK_ADAPTER="a"))
    nowhere = "http://127.0.0.1:1"
    others = (HttpPayeeRegistry(nowhere)._client, BankServicePoint(nowhere, "k")._client)
    for client in (connector.http, connector.http_b, *others):
        pool = client._transport._pool
        assert pool._keepalive_expiry == settings.IDLE_CONNECTION_S
        # пределы прежние: Limits с одним сроком простоя снимал их вовсе — соединений становилось сколько угодно
        assert (pool._max_connections, pool._max_keepalive_connections) == (100, 20)


def test_site_turns_the_tz_bank_and_its_model_on_unless_told_otherwise():
    """Банк из ТЗ на сайте — с помощником и моделью (слово человека 01.12, 15:15). Заданное на сервере — главнее."""
    env: dict[str, str] = {}
    prepare_env(env)
    assert env["HW_BANK_TZ"] == "1" and env["HW_TZ_CLOUD_MODEL"] == "1"
    closed = {"HW_BANK_TZ": "0", "HW_TZ_CLOUD_MODEL": "0"}
    prepare_env(closed)
    assert closed["HW_BANK_TZ"] == "0" and closed["HW_TZ_CLOUD_MODEL"] == "0"
