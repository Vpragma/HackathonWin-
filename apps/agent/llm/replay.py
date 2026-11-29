"""Режим повтора (docs/14, раздел 2): записанные ответы модели отдаются по смыслу запроса, а не по байтам.

Запись — `AGENT_LLM_MODE=record` (или `start.bat --record`): продукт работает на настоящей модели и сохраняет каждую
пару «что ушло в модель → что она ответила» в `demo/replay/*.jsonl`. Повтор — `AGENT_LLM_MODE=replay`
(`start.bat --replay`): модель не вызывается совсем, сеть не нужна; на знакомый запрос отдаётся записанный ответ,
на незнакомый отвечают встроенные правила — показ не падает никогда.

Смысл запроса — назначение обращения, реплики человека (как он их написал, имена — метками) и операции, которые
модель уже вызвала в этом ходе (имена и аргументы без изменчивых номеров). Ответы банка в ключ не входят: остатки,
номера документов и время между запусками меняются, а смысл — нет. Записан только ответ модели: проверки, сверка
чисел, подпись и банк в повторе — настоящие.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from apps.agent.llm.base import HealthState, LLMProvider, LLMRequest, LLMResponse

CODE_CHECK = "Проверка кода:"  # указание кода модели при повторе («ответ не принят…») — не реплика человека
# изменчивые идентификаторы: документ, вложение, след, диалог, код подписи, событие журнала
VOLATILE_ID_RE = re.compile(r"\b(doc|att|tr|ses|ch|ev|chg|inv)_[0-9A-Za-z_]+\b")
SPACES_RE = re.compile(r"\s+")


def _text(value: str | None) -> str:
    return SPACES_RE.sub(" ", (value or "").strip().lower().replace("ё", "е")).strip(" .!?…")


def _args(arguments: dict[str, Any]) -> str:
    raw = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
    return VOLATILE_ID_RE.sub(lambda m: f"<{m.group(1)}>", raw)


def meaning_key(req: LLMRequest) -> str:
    """Ключ записи по смыслу: назначение, реплики человека и вызовы операций этого хода (без ответов банка)."""
    parts = [f"p:{req.purpose}"]
    for m in req.messages:
        if m.role == "user" and not (m.content or "").startswith(CODE_CHECK):
            parts.append(f"u:{_text(m.content)}")
        elif m.role == "assistant":
            for call in m.tool_calls:
                parts.append(f"c:{call.name}:{_args(call.arguments)}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _last_user(req: LLMRequest) -> str:
    for m in reversed(req.messages):
        if m.role == "user" and not (m.content or "").startswith(CODE_CHECK):
            return (m.content or "")[:200]
    return ""


class ReplayStore:
    """Записи ответов модели: JSON Lines, одна строка на обращение."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._records: dict[str, dict[str, Any]] = {}
        self._loaded = False

    def load(self) -> None:
        self._records.clear()
        if self.directory.is_dir():
            for path in sorted(self.directory.glob("*.jsonl")):
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        item = json.loads(line)
                        self._records[item["key"]] = item
        self._loaded = True

    def get(self, key: str) -> dict[str, Any] | None:
        if not self._loaded:
            self.load()
        return self._records.get(key)

    def __len__(self) -> int:
        if not self._loaded:
            self.load()
        return len(self._records)

    def append(self, name: str, req: LLMRequest, resp: LLMResponse) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        item = {
            "key": meaning_key(req),
            "purpose": req.purpose,
            "last_user": _last_user(req),
            "recorded_at": datetime.now(UTC).strftime("%d.%m.%Y"),
            "model": resp.model,
            "response": json.loads(resp.model_dump_json(exclude={"raw_content"})),
        }
        with (self.directory / f"{name}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        self._records[item["key"]] = item


class RecordingProvider:
    """Настоящая модель, каждый ответ которой записывается для повтора."""

    def __init__(self, inner: LLMProvider, store: ReplayStore, name: str) -> None:
        self.inner = inner
        self.store = store
        self.record_name = name
        self.name = getattr(inner, "name", "claude")
        # предохранитель и чтение снимков моделью — у настоящего провайдера
        self.ledger = getattr(inner, "ledger", None)

    def __getattr__(self, item: str) -> Any:
        return getattr(self.inner, item)

    async def complete(self, req: LLMRequest) -> LLMResponse:
        resp = await self.inner.complete(req)
        self.store.append(self.record_name, req, resp)
        return resp

    async def health(self) -> HealthState:
        return await self.inner.health()


class MeaningReplayProvider:
    """Повтор: модель не вызывается; знакомый запрос — записанный ответ, незнакомый — встроенные правила."""

    name = "replay"

    def __init__(self, store: ReplayStore, fallback: LLMProvider) -> None:
        self.store = store
        self.fallback = fallback

    async def complete(self, req: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        record = self.store.get(meaning_key(req))
        if record is None:
            return await self.fallback.complete(req)
        out = LLMResponse.model_validate(record["response"])
        out.latency_ms = int((time.perf_counter() - started) * 1000)
        # пометка «ответ из записи от такой-то даты» — в журнале, в «Что видела модель» и на служебном экране
        out.model = f"запись {record.get('recorded_at', '')}: {record.get('model') or out.model}"
        out.usage = out.usage.model_copy(update={"cost_usd": Decimal("0")})  # повтор ничего не стоит
        return out

    async def health(self) -> HealthState:
        return "рабочий"
