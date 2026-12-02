"""Выбор провайдера модели по общим настройкам проекта (`apps/common/settings.py`)."""

from __future__ import annotations

from pathlib import Path

from apps.agent.llm.base import LLMProvider
from apps.agent.llm.budget import BudgetGuard, EventSink, SpendLedger
from apps.agent.llm.cassette import CassetteStore, ReplayProvider
from apps.agent.llm.stub import StubProvider
from apps.common.settings import ALLOWED_CLAUDE_MODELS, ROOT, Settings

CASSETTE_DIR = ROOT / "apps" / "agent" / "cassettes"
REPLAY_DIR = ROOT / "demo" / "replay"  # записи ответов модели для показа без сети (docs/14, раздел 2)
# Глубина мышления модели для нашего цикла: короткие решения «какую операцию вызвать».
DEFAULT_EFFORT = "low"


def spend_file(settings: Settings) -> Path:
    """Счётчик расхода за сутки: в каталоге данных сервиса помощника."""
    return settings.data_dir / "agent" / "llm_spend.json"


def ca_file(settings: Settings) -> str | None | bool:
    """Файл сертификата GigaChat: путь (относительный — от папки проекта), None — не задан, False — файла нет."""
    raw = (settings.gigachat_ca_bundle or "").strip()
    if not raw:
        return None
    path = Path(raw) if Path(raw).is_absolute() else ROOT / raw
    return str(path) if path.is_file() else False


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
    replay_dir: Path | None = None,
) -> LLMProvider:
    """Провайдер с учётом режима показа: повтор — без модели и сети, запись — настоящая модель с записью ответов."""
    from datetime import UTC, datetime

    from apps.agent.llm.replay import MeaningReplayProvider, RecordingProvider, ReplayStore

    folder = replay_dir or REPLAY_DIR
    if settings.llm_mode == "replay":
        if on_event is not None:
            on_event({"event": "state", "actor": "system", "result_brief": "режим повтора: ответы модели — из записи"})
        return MeaningReplayProvider(ReplayStore(folder), StubProvider())
    live = _make_live(settings, on_event, cassette_dir)
    if settings.llm_mode == "record" and not isinstance(live, StubProvider):
        return RecordingProvider(live, ReplayStore(folder), name=f"record-{datetime.now(UTC).date().isoformat()}")
    return live


def _make_live(
    settings: Settings,
    on_event: EventSink | None = None,
    cassette_dir: Path | None = None,
) -> LLMProvider:
    """`auto`: ключ есть — Claude с предохранителем бюджета, нет — заглушка. `openai_compat` — свой сервер с API
    Chat Completions (локальная модель), `gigachat` — GigaChat API. Не настроено — заглушка и запись в журнал."""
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

            inner: LLMProvider = ClaudeProvider(
                settings.claude_api_key,
                model=settings.llm_model,
                effort=DEFAULT_EFFORT,
                timeout_s=settings.llm_timeout_s,
            )
            backup = (settings.llm_fallback_model or "").strip()
            if backup and backup != settings.llm_model and backup in ALLOWED_CLAUDE_MODELS:
                from apps.agent.llm.failover import Failover

                spare = ClaudeProvider(
                    settings.claude_api_key, model=backup, effort=DEFAULT_EFFORT, timeout_s=settings.llm_timeout_s
                )
                inner = Failover(inner, spare, on_switch=on_event)
        except ImportError:
            note("LLM_SDK_MISSING", "Библиотека anthropic не установлена, отвечает заглушка")
            return fallback
        ledger = SpendLedger(spend_file(settings))
        return BudgetGuard(
            inner, fallback, ledger, settings.llm_budget_usd, on_event=on_event, total_usd=settings.llm_total_usd
        )
    if kind == "openai_compat":
        url = (settings.openai_compat_url or "").strip()
        model = (settings.openai_compat_model or "").strip()
        if not url or not model:
            note("LLM_NOT_CONFIGURED", "Адрес или имя модели сервера не заданы, отвечает заглушка")
            return fallback
        from apps.agent.llm.openai_compat import OpenAICompatProvider

        # свой сервер: счёт за токены не выставляется, предохранитель расхода не нужен
        reasoning = (settings.openai_compat_reasoning or "").strip() or None
        return OpenAICompatProvider(url, model, api_key=settings.openai_compat_key, timeout_s=settings.llm_timeout_s,
                                    reasoning=reasoning)  # fmt: skip
    if kind == "gigachat":
        key = settings.gigachat_auth_key
        if key is None or not key.get_secret_value().strip():
            note("LLM_NO_KEY", "Ключа GigaChat нет, отвечает заглушка")
            return fallback
        ca = ca_file(settings)
        if ca is False:
            note("LLM_NOT_CONFIGURED", "Файла сертификата GigaChat нет, отвечает заглушка")
            return fallback
        from apps.agent.llm.gigachat import GigaChatProvider

        giga = GigaChatProvider(
            key,
            model=settings.gigachat_model,
            scope=settings.gigachat_scope,
            ca_bundle=ca or None,
            timeout_s=settings.llm_timeout_s,
        )
        ledger = SpendLedger(spend_file(settings))
        return BudgetGuard(
            giga, fallback, ledger, settings.llm_budget_usd, on_event=on_event, total_usd=settings.llm_total_usd
        )
    note("LLM_PROVIDER_NOT_READY", f"Провайдер {kind} ещё не подключён, отвечает заглушка")
    return fallback
