"""Строка запуска сайта говорит, какие секреты на месте, и не печатает ни одного значения."""

from __future__ import annotations

import pytest

from apps.common import settings
from apps.site.__main__ import PASSWORD_MIN, SECRET_NAMES, prepare_env, secret_state


@pytest.mark.security
@pytest.mark.parametrize("name", SECRET_NAMES)
def test_state_says_nothing_about_value(name):
    value = "sk-ant-" + "z" * 20 if name == "AGENT_CLAUDE_API_KEY" else "очень-секретное-значение"
    said = secret_state(name, {name: value})
    assert said == "есть" and value[:6] not in said


def test_states():
    assert secret_state("HW_PASSWORD_CLIENT", {}) == "нет"
    assert secret_state("HW_PASSWORD_CLIENT", {"HW_PASSWORD_CLIENT": "  "}) == "пусто"
    assert secret_state("HW_PASSWORD_CLIENT", {"HW_PASSWORD_CLIENT": "1234"}) == "короче 8 знаков"
    assert secret_state("HW_PASSWORD_CLIENT", {"HW_PASSWORD_CLIENT": "${{shared.X}}"}) == "ссылка не подставлена"
    assert secret_state("AGENT_CLAUDE_API_KEY", {"AGENT_CLAUDE_API_KEY": "ключ"}) == "не похож на ключ"
    assert PASSWORD_MIN == settings.PASSWORD_MIN


@pytest.mark.security
def test_service_key_is_new_every_start_and_console_is_off():
    one: dict[str, str] = {"HW_BANK_SERVICE_KEY": "задан снаружи", "HW_DEMO_CONSOLE": "1", "HW_HOST": "0.0.0.0"}
    two: dict[str, str] = {}
    prepare_env(one)
    prepare_env(two)
    assert one["HW_BANK_SERVICE_KEY"] != two["HW_BANK_SERVICE_KEY"] and len(one["HW_BANK_SERVICE_KEY"]) > 30
    assert one["HW_DEMO_CONSOLE"] == "0" and one["HW_HOST"] == "127.0.0.1" and one["HW_PUBLIC"] == "1"


def test_address_and_data_come_from_the_host():
    env = {"RAILWAY_PUBLIC_DOMAIN": "example.test", "RAILWAY_VOLUME_MOUNT_PATH": "/data"}
    prepare_env(env)
    assert env["HW_WEB_URL"] == "https://example.test" and env["HW_DATA_DIR"] == "/data"
