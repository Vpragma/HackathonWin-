"""Проверка GigaChat на этом компьютере: тот же запрос, что уходит с сайта, и ответ сервера Сбера словами.

    py scripts\\giga_check.py                       вход, один ход банка из ТЗ через GigaChat, проверка функций
    py scripts\\giga_check.py "Что посоветуешь?"    свой вопрос для хода

Зачем: 02.12 22:44–22:50 на сайте GigaChat отвечал ошибкой (вход проходил, запрос к модели — нет), а облако, где
работает второй Claude, до серверов Сбера не достаёт. Здесь видно всё сразу:
1. вход (токен) — да или ошибка сервиса входа;
2. один ход помощника банка из ТЗ (данные work/tz/data-v2, клиент 2000000020) через GigaChat: каждый запрос к модели —
   размер и код ответа, отказ — словами сервера;
3. каждая функция из этого запроса — через проверку Сбера `POST /functions/validate`; печатаются только замечания.

Ключ и токен скрипт берёт из .env через настройки проекта и нигде не печатает. Деньги: несколько запросов к GigaChat.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
NOW = "2026-12-02T12:00:00+03:00"
PHRASE = "Привет! Чем ты можешь помочь моему бизнесу?"


def build(settings: Any) -> Any:
    """Провайдер GigaChat так же, как на сайте (factory), но без предохранителя расхода: нужен сам ответ сервера."""
    from apps.agent.llm.factory import ca_file
    from apps.agent.llm.gigachat import GigaChatProvider

    key = settings.gigachat_auth_key
    if key is None or not key.get_secret_value().strip():
        sys.exit("Ключа GigaChat в .env нет (AGENT_GIGACHAT_AUTH_KEY)")
    ca = ca_file(settings)
    if ca is False:
        sys.exit(f"Файла сертификата нет: {settings.gigachat_ca_bundle}")
    return GigaChatProvider(key, model=settings.gigachat_model, scope=settings.gigachat_scope, ca_bundle=ca or None,
                            timeout_s=settings.llm_timeout_s)  # fmt: skip


def main(argv: list[str]) -> int:
    from apps.agent.llm.base import LLMError
    from apps.agent.tests.tz_site import TzSite
    from apps.common.settings import load_settings

    settings = load_settings()
    ca = "задан" if settings.gigachat_ca_bundle else "не задан"
    print(f"Модель {settings.gigachat_model}, область {settings.gigachat_scope}, сертификат {ca}")
    # у каждого шага свой провайдер: клиент httpx нельзя переносить из одного цикла событий в другой
    try:
        asyncio.run(build(settings)._access_token())
    except LLMError as err:
        print(f"1. Вход: НЕТ — {err.code}: {err.message}")
        return 1
    print("1. Вход: да, токен получен")
    provider = build(settings)

    sent: list[dict[str, Any]] = []

    async def on_request(request: Any) -> None:
        if request.url.path.endswith("/chat/completions"):
            sent.append(json.loads(request.content))
            print(f"   запрос к модели: {len(request.content)} байт, функций {len(sent[-1].get('functions', []))}")

    async def on_response(response: Any) -> None:
        if response.request.url.path.endswith("/chat/completions"):
            await response.aread()
            words = response.text[:300] if response.status_code >= 400 else "ответ получен"
            print(f"   ответ модели: {response.status_code} — {words}")

    provider._client.event_hooks = {"request": [on_request], "response": [on_response]}
    phrase = " ".join(argv) or PHRASE
    print(f"2. Ход банка из ТЗ через GigaChat: «{phrase}»")
    with tempfile.TemporaryDirectory() as tmp:
        site = TzSite(Path(tmp), provider=provider, now=NOW, isolated=False, HW_TZ_DATA_DIR="work/tz/data-v2",
                      HW_TZ_CLOUD_MODEL=True)  # fmt: skip
        reply = site.chat(phrase)
        print(f"   ответил: {reply.get('model') or 'код (без модели)'}; подпись: {reply.get('summary_reason') or '—'}")
        print(f"   текст: {str(reply.get('summary') or '')[:200]}")
        for row in site.journal_text().splitlines():
            event = json.loads(row)
            if event.get("event") == "llm_call" and event.get("status") == "error":
                print(f"   ОШИБКА МОДЕЛИ: {event.get('error_code')} — {event.get('result_brief')}")
    if not sent:
        print("   до GigaChat запрос не дошёл: ответил код. Задайте вопрос, который код не понимает.")
        return 0

    print("3. Проверка функций сервером Сбера (POST /functions/validate):")

    async def validate(functions: list[dict[str, Any]]) -> int:
        checker = build(settings)
        await checker._access_token()
        bad = 0
        for fn in functions:
            resp = await checker._client.post("/functions/validate", json=fn, headers=checker._headers())
            try:
                data = resp.json()
            except ValueError:
                data = {}
            errors = data.get("errors") if isinstance(data, dict) else None
            if resp.status_code == 200 and not errors:
                continue
            bad += 1
            print(f"   {fn['name']}: {resp.status_code} — {' '.join(resp.text.split())[:300]}")
        return bad

    functions = sent[0].get("functions", [])
    bad = asyncio.run(validate(functions))
    print(f"   с замечаниями: {bad} из {len(functions)}" if bad else f"   замечаний нет ни у одной из {len(functions)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
