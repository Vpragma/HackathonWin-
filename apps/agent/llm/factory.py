"""Выбор провайдера модели по общим настройкам проекта (`apps/common/settings.py`)."""

from __future__ import annotations

from pathlib import Path

from apps.agent.llm.base import LLMProvider
from apps.agent.llm.budget import BudgetGuard, EventSink, SpendLedger
from apps.agent.llm.cassette import CassetteStore, ReplayProvider
from apps.agent.llm.stub import StubProvider
from apps.common.settings import ALLOWED_CLAUDE_MODELS, ROOT, Settings

CASSETTE_DIR = ROOT / "apps" / "agent" / "cassettes"
# Глубина мышления модели для нашего цикла: короткие решения «какую операцию вызвать».
DEFAULT_EFFORT = "low"


def spend_file(settings: Settings) -> Path:
    """Счётчик расхода за сутки: в каталоге данных сервиса помощника."""
    return settings.data_dir / "agent" / "llm_spend.json"


def make_stub(settings: Settings, cassette_dir: Path | None = None, strict_replay: bool = False) -> LLMProvider:
    rules = StubProvider()
    if settings.stub_mode == "replay":
        store = CassetteStore(cassette_dir or CASSETTE_DIR)
        return ReplayProvider(store, fallback=None if strict_replay else rules)
    return rules


def make_provider(
    settings: Settings,
    on_event: EventSink | None = None,
    cassette_dir: Path | None = None,
) -> LLMProvider:
    """`auto`: ключ есть — Claude с предохранителем бюджета, нет — заглушка."""
    kind = settings.effective_llm_provider
    fallback = make_stub(settings, cassette_dir)

    def note(code: str, text: str) -> None:
        if on_event is not None:
            on_event({"event": "error", "actor": "system", "error_code": code, "result_brief": text})

    if kind == "stub":
        return fallback
    if kind == "claude":
        if not settings.has_claude_key or settings.claude_api_key is None:
            note("LLM_NO_KEY", "Ключа Claude нет, отвечает заглушка")
            return fallback
        if settings.llm_model not in ALLOWED_CLAUDE_MODELS:
            note("LLM_MODEL_NOT_ALLOWED", f"Модель {settings.llm_model} не разрешена, отвечает заглушка")
            return fallback
        try:
            from apps.agent.llm.claude import ClaudeProvider

            inner = ClaudeProvider(
                settings.claude_api_key,
                model=settings.llm_model,
                effort=DEFAULT_EFFORT,
                timeout_s=settings.llm_timeout_s,
            )
        except ImportError:
            note("LLM_SDK_MISSING", "Библиотека anthropic не установлена, отвечает заглушка")
            return fallback
        ledger = SpendLedger(spend_file(settings))
        return BudgetGuard(inner, fallback, ledger, settings.llm_budget_usd, on_event=on_event)
    note("LLM_PROVIDER_NOT_READY", f"Провайдер {kind} ещё не подключён, отвечает заглушка")
    return fallback
