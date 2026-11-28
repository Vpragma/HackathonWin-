"""Записи ответов модели для режима воспроизведения: тесты и демо без сети (docs/05, раздел 10).

Формат — JSON Lines, одна строка на обращение: `{"key": …, "purpose": …, "last_user": …, "response": {…}}`.
В запись попадают только обезличенные данные: запрос к модели уже содержит метки вместо имён и счетов.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from apps.agent.llm.base import HealthState, LLMError, LLMProvider, LLMRequest, LLMResponse


class CassetteStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._records: dict[str, LLMResponse] = {}
        self._loaded = False

    def load(self) -> None:
        self._records.clear()
        if self.directory.is_dir():
            for path in sorted(self.directory.glob("*.jsonl")):
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    item = json.loads(line)
                    self._records[item["key"]] = LLMResponse.model_validate(item["response"])
        self._loaded = True

    def get(self, key: str) -> LLMResponse | None:
        if not self._loaded:
            self.load()
        return self._records.get(key)

    def __len__(self) -> int:
        if not self._loaded:
            self.load()
        return len(self._records)

    def append(self, name: str, req: LLMRequest, resp: LLMResponse) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        key = req.cassette_key()
        item = {
            "key": key,
            "purpose": req.purpose,
            "last_user": req.last_user_text()[:200],
            "response": json.loads(resp.model_dump_json()),
        }
        with (self.directory / f"{name}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        self._records[key] = resp


class RecordingProvider:
    """Обёртка над настоящей моделью: отвечает как она и записывает каждый ответ в кассету."""

    def __init__(self, inner: LLMProvider, store: CassetteStore, cassette_name: str) -> None:
        self.inner = inner
        self.store = store
        self.cassette_name = cassette_name
        self.name = f"record:{inner.name}"

    async def complete(self, req: LLMRequest) -> LLMResponse:
        resp = await self.inner.complete(req)
        self.store.append(self.cassette_name, req, resp)
        return resp

    async def health(self) -> HealthState:
        return await self.inner.health()


class ReplayProvider:
    """Воспроизводит записанные ответы. Промах — ошибка `REPLAY_MISS` или запасной провайдер."""

    name = "stub-replay"

    def __init__(self, store: CassetteStore, fallback: LLMProvider | None = None) -> None:
        self.store = store
        self.fallback = fallback

    async def complete(self, req: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        found = self.store.get(req.cassette_key())
        if found is not None:
            out = found.model_copy(deep=True)
            out.latency_ms = int((time.perf_counter() - started) * 1000)
            out.model = "stub-replay"
            return out
        if self.fallback is not None:
            return await self.fallback.complete(req)
        raise LLMError("REPLAY_MISS", "Нет записанного ответа модели для этого запроса")

    async def health(self) -> HealthState:
        return "рабочий"
