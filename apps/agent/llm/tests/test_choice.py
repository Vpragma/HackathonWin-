"""Выбор модели посетителем (чип помощника банка из ТЗ): только для своих реплик, в пределах контура и пульта."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr

from apps.agent.llm.base import LLMMessage, LLMRequest
from apps.agent.llm.budget import BudgetGuard
from apps.agent.llm.choice import ModelChoice, kind_of
from apps.agent.llm.claude import ClaudeProvider
from apps.agent.llm.factory import ca_file, make_provider
from apps.agent.llm.gigachat import GigaChatProvider
from apps.agent.llm.stub import StubProvider
from apps.common.settings import load_settings

pytestmark = pytest.mark.security
# профиль запуска человека: только ему разрешена настоящая модель; ключи — выдуманные, сети нет
LIVE = {"HW_PROFILE": "demo", "AGENT_LLM_PROVIDER": "claude", "AGENT_CLAUDE_API_KEY": "k",
        "AGENT_GIGACHAT_AUTH_KEY": "k"}  # fmt: skip


def choice(tmp_path, **env) -> tuple[ModelChoice, object]:
    settings = load_settings(HW_DATA_DIR=str(tmp_path), **LIVE, **env)
    return ModelChoice(settings, StubProvider()), make_provider(settings)


def test_visitor_choice_and_chip(tmp_path):
    pick, general = choice(tmp_path, HW_TZ_CLOUD_MODEL=True)
    assert kind_of(general) == "claude" and isinstance(general, BudgetGuard)
    assert pick.provider(None, general, "tz") is None
    assert pick.provider("claude", general, "tz") is None  # она и так отвечает
    giga = pick.provider("gigachat", general, "tz")
    assert isinstance(giga, BudgetGuard) and isinstance(giga.inner, GigaChatProvider)  # под предохранителем расхода
    assert pick.provider("gigachat", general, "tz") is giga  # не собирается заново: токен живёт в клиенте
    assert isinstance(pick.provider("rules", general, "tz"), StubProvider)
    assert pick.provider("чужая", general, "tz") is None
    active = [o["id"] for o in pick.options("gigachat", general, "tz") if o["active"]]
    assert active == ["gigachat"]
    assert [o["id"] for o in pick.options(None, general, "tz") if o["active"]] == ["claude"]


def test_only_for_the_tz_bank(tmp_path):
    pick, general = choice(tmp_path, HW_TZ_CLOUD_MODEL=True)
    for bank in ("a", "b", None):
        assert pick.provider("gigachat", general, bank) is None
        assert pick.options("gigachat", general, bank) == []


def test_closed_contour_and_admin_rules_are_stronger(tmp_path):
    pick, general = choice(tmp_path)  # контур закрыт
    assert pick.provider("gigachat", general, "tz") is None
    assert [o["id"] for o in pick.options("gigachat", general, "tz") if o["active"]] == ["rules"]
    pick, _ = choice(tmp_path, HW_TZ_CLOUD_MODEL=True)
    assert pick.provider("claude", StubProvider(), "tz") is None  # в пульте включены правила
    ready = {o["id"]: o["ready"] for o in pick.options(None, StubProvider(), "tz")}
    assert ready == {"claude": False, "gigachat": False, "rules": True}


def test_no_certificate_file_no_gigachat(tmp_path):
    missing = str(tmp_path / "missing.pem")
    pick, general = choice(tmp_path, HW_TZ_CLOUD_MODEL=True, AGENT_GIGACHAT_CA_BUNDLE=missing)
    assert ca_file(pick.settings) is False
    assert pick.provider("gigachat", general, "tz") is None
    assert {o["id"]: o["ready"] for o in pick.options(None, general, "tz")}["gigachat"] is False
    events: list[dict] = []
    only = load_settings(HW_DATA_DIR=str(tmp_path), **{**LIVE, "AGENT_LLM_PROVIDER": "gigachat"},
                         AGENT_GIGACHAT_CA_BUNDLE=missing)  # fmt: skip
    assert isinstance(make_provider(only, on_event=events.append), StubProvider)
    assert events[-1]["error_code"] == "LLM_NOT_CONFIGURED"


def test_relative_certificate_path_is_from_the_project(tmp_path):
    assert ca_file(load_settings(AGENT_GIGACHAT_CA_BUNDLE="conftest.py")).endswith("conftest.py")
    assert ca_file(load_settings(AGENT_GIGACHAT_CA_BUNDLE="")) is None


async def test_gigachat_without_connection_is_a_typed_error():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("certificate verify failed")

    giga = GigaChatProvider(SecretStr("k"), transport=httpx.MockTransport(refuse))
    assert await giga.health() == "не рабочий"
    with pytest.raises(Exception, match="Нет связи"):
        await giga.complete(LLMRequest(system="", messages=[LLMMessage(role="user", content="привет")], tools=[]))


def test_claude_kind():
    assert kind_of(ClaudeProvider(SecretStr("k"))) == "claude"
    assert kind_of(StubProvider()) == "rules"
