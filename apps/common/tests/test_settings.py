from decimal import Decimal
from pathlib import Path

import pytest

from apps.common import keycheck
from apps.common.settings import ROOT, Settings, load_settings


def clean(**values) -> Settings:
    """Настройки без файла .env и без окружения процесса."""
    return Settings(_env_file=None, **values)


def test_defaults_are_working_names_and_human_ports():
    settings = clean()
    assert settings.product_name == "Помощник"
    assert settings.bank_name == "Учебный банк"
    assert settings.max_steps == 8
    assert settings.llm_model == "claude-haiku-5-5"
    assert settings.llm_budget_usd == Decimal("15")


def test_ports_follow_port_base():
    settings = clean(HW_PORT_BASE=8210)
    assert settings.bank_url == "http://127.0.0.1:8210"
    assert settings.agent_url == "http://127.0.0.1:8211"
    assert settings.bank_b_url == "http://127.0.0.1:8212"
    assert settings.registry_url == "http://127.0.0.1:8213"
    assert clean(HW_PORT_BASE=8210, AGENT_BANK_URL="http://bank.test/").bank_url == "http://bank.test"
    assert clean(HW_BANK_URL="http://bank2.test").bank_url == "http://bank2.test"
    assert clean(HW_WEB_URL="http://localhost:5173/").card_url("doc_1") == "http://localhost:5173/documents/doc_1"


def test_data_dir_is_inside_project_by_default():
    settings = clean(HW_DATA_DIR="data/tester")
    assert settings.data_dir == ROOT / "data" / "tester"
    assert Path(settings.data_dir).is_absolute()


def test_bank_demo_settings_and_clock():
    settings = clean()
    assert settings.bank_processing_delay_ms == 1500
    assert settings.frozen_now is None
    frozen = clean(HW_FROZEN_NOW="2026-12-01T10:00:00+03:00").make_clock()
    assert frozen.today().isoformat() == "2026-12-01"
    assert frozen.now() == frozen.now(), "остановленные часы не идут"


@pytest.mark.security
def test_bank_service_key_has_no_default_outside_tests(monkeypatch):
    """Ошибка tcc20: ключ не задан — служебные точки банка закрыты; строки по умолчанию в репозитории нет."""
    settings = clean()
    assert settings.bank_service_key is None
    assert settings.service_key is None
    assert Settings.model_fields["bank_service_key"].default is None
    assert clean(HW_BANK_SERVICE_KEY="  ").service_key is None
    assert clean(HW_BANK_SERVICE_KEY="k1").service_key == "k1"
    assert clean().demo_console is False
    # В режиме тестов ключ есть, вне тестов — нет.
    monkeypatch.setenv("HW_TESTING", "1")
    monkeypatch.delenv("HW_BANK_SERVICE_KEY", raising=False)
    assert load_settings().service_key
    monkeypatch.delenv("HW_TESTING")
    assert Settings(_env_file=None).service_key is None


def test_service_data_dir_is_created_under_data_dir(tmp_path):
    settings = clean(HW_DATA_DIR=str(tmp_path))
    path = settings.service_data_dir("agent")
    assert path == tmp_path / "agent"
    assert path.is_dir()


@pytest.mark.security
def test_auto_provider_is_stub_without_key_and_claude_with_key(monkeypatch):
    monkeypatch.delenv("HW_LIVE_LLM", raising=False)
    demo = {"HW_PROFILE": "demo"}
    assert clean(AGENT_LLM_PROVIDER="auto", **demo).effective_llm_provider == "stub"
    assert clean(AGENT_LLM_PROVIDER="auto", AGENT_CLAUDE_API_KEY="  ", **demo).effective_llm_provider == "stub"
    assert clean(AGENT_LLM_PROVIDER="auto", AGENT_CLAUDE_API_KEY="k", **demo).effective_llm_provider == "claude"
    assert clean(AGENT_LLM_PROVIDER="stub", AGENT_CLAUDE_API_KEY="k", **demo).effective_llm_provider == "stub"
    assert clean(AGENT_LLM_PROVIDER="claude", **demo).effective_llm_provider == "stub", "нет ключа — заглушка"


@pytest.mark.security
def test_real_model_only_for_human_launch_or_explicit_permission(monkeypatch):
    """Случай 28.11: прогон сценариев вне pytest взял ключ из .env и потратил деньги.

    Теперь настоящая модель доступна только профилям demo и public (запуск человека) или при HW_LIVE_LLM=1.
    Процесс без профиля, запуск роли, раннер сценариев — всегда заглушка, даже с рабочим ключом.
    """
    monkeypatch.delenv("HW_LIVE_LLM", raising=False)
    monkeypatch.delenv("HW_PROFILE", raising=False)
    key = {"AGENT_CLAUDE_API_KEY": "k"}
    assert clean(**key).profile == "dev"
    for provider in ("auto", "claude"):
        assert clean(AGENT_LLM_PROVIDER=provider, **key).effective_llm_provider == "stub"
        assert clean(AGENT_LLM_PROVIDER=provider, HW_PROFILE="tester", **key).effective_llm_provider == "stub"
        assert clean(AGENT_LLM_PROVIDER=provider, HW_PROFILE="demo", **key).effective_llm_provider == "claude"
        assert clean(AGENT_LLM_PROVIDER=provider, HW_PROFILE="public", **key).effective_llm_provider == "claude"
    monkeypatch.setenv("HW_LIVE_LLM", "1")
    assert clean(AGENT_LLM_PROVIDER="auto", HW_PROFILE="tester", **key).effective_llm_provider == "claude"


@pytest.mark.security
def test_key_is_never_printed():
    settings = clean(AGENT_CLAUDE_API_KEY="very-secret-value")
    assert "very-secret-value" not in repr(settings)
    assert "very-secret-value" not in str(settings.model_dump())
    assert "very-secret-value" not in settings.model_dump_json()


@pytest.mark.security
def test_tests_never_get_real_provider_or_key(monkeypatch):
    """В режиме тестов .env не читается и модель — заглушка, даже если ключ есть в окружении."""
    monkeypatch.setenv("HW_TESTING", "1")
    monkeypatch.delenv("HW_LIVE_LLM", raising=False)
    monkeypatch.setenv("AGENT_CLAUDE_API_KEY", "leaked-into-environment")
    monkeypatch.setenv("AGENT_LLM_PROVIDER", "claude")
    settings = load_settings()
    assert settings.effective_llm_provider == "stub"
    assert not settings.has_claude_key


def test_keycheck_without_key_says_no_key_and_does_not_call_network():
    assert keycheck.check_key(clean()) == ("ключа нет", "empty")
    assert keycheck.check_key(clean(AGENT_CLAUDE_API_KEY="")) == ("ключа нет", "empty")


@pytest.mark.security
def test_keycheck_never_reveals_key_or_server_text(monkeypatch, capsys):
    import anthropic

    class Boom(Exception):
        pass

    class FakeMessages:
        def create(self, **kwargs):
            raise Boom("server said: key=very-secret-value is wrong")

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "very-secret-value"  # ключ передан явно
            self.messages = FakeMessages()

        def close(self):
            pass

    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)
    monkeypatch.setattr(keycheck, "load_settings", lambda: clean(AGENT_CLAUDE_API_KEY="very-secret-value"))
    code = keycheck.main(["--why"])
    out = capsys.readouterr().out
    assert code == 1
    assert out.splitlines() == ["ключ не рабочий", "other"]
    assert "very-secret-value" not in out


def test_keycheck_reports_working_key(monkeypatch):
    import anthropic

    calls = []

    class FakeMessages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return object()

    class FakeClient:
        def __init__(self, **kwargs):
            self.messages = FakeMessages()

        def close(self):
            pass

    monkeypatch.setattr(anthropic, "Anthropic", FakeClient)
    assert keycheck.check_key(clean(AGENT_CLAUDE_API_KEY="k")) == ("ключ рабочий", "ok")
    assert len(calls) == 1, "проверка — ровно один запрос"
    assert calls[0]["model"] == "claude-haiku-5-5"
    assert calls[0]["max_tokens"] <= 16
    assert "temperature" not in calls[0]


@pytest.mark.security
def test_channel_secrets_are_optional_and_never_printed():
    settings = clean()
    assert settings.telegram_token is None
    assert settings.mcp_access_token is None
    secret = clean(HW_TELEGRAM_TOKEN="123:telegram-secret", HW_MCP_ACCESS_TOKEN="mcp-access-secret")
    dumped = repr(secret) + secret.model_dump_json()
    assert "telegram-secret" not in dumped
    assert "mcp-access-secret" not in dumped
    # У каналов нет настроек для пропусков подписи и телефона.
    for name in Settings.model_fields:
        assert "sign_token" not in name and "phone_token" not in name, name
