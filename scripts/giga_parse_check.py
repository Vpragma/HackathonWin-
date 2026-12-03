"""Разбор просьбы на настоящем GigaChat: те же фразы, что ломались на сайте, — с разбором и без.

    py scripts\\giga_parse_check.py                  12 фраз: разбор GigaChat и ответ помощника
    py scripts\\giga_parse_check.py "своя фраза"     одна своя фраза

Зачем: 03.12 разбор просьбы (инструкция разборщика из core/understand.py, раньше — только у Claude Haiku) включён и
для GigaChat. Скрипт показывает по каждой фразе: что GigaChat понял (одна строка разбора), сколько ждали и первые строки
ответа. В конце — сколько фраз GigaChat разобрал по форме. Ключ — из .env (AGENT_GIGACHAT_AUTH_KEY), не печатается.
Деньги: два запроса к GigaChat на фразу (разбор и, если нужно, ход), пакет Lite.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
NOW = "2026-12-03T12:00:00+03:00"
PHRASES = (
    "Сколько я потратил в ноябре с обоих счетов, кому ушло больше всего и сколько пришло?",
    "Дай реквизиты моего второго счёта",
    "Сравни траты в октябре и ноябре",
    "Не создавай платёж, просто скажи, сколько я платил Бете в ноябре",
    "Сколько пришло денег на счёт 0020 за последние три месяца?",
    "Есть ли у меня задвоенные платежи?",
    "Что у меня сейчас на подписи и что в обработке?",
    "Сколько я потратил с 15 по 20 ноября?",
    "Почему отклонили мой последний платёж?",
    "Колькі ў мяне грошай на рахунках?",
    "How much money do I have on my accounts?",
    "Хватит ли мне денег до конца месяца, если учитывать только аренду и налоги?",
)


def main(argv: list[str]) -> int:
    from apps.agent.tests.tz_site import TzSite
    from apps.common.settings import load_settings
    from scripts.giga_check import build

    settings = load_settings()
    print(f"Модель {settings.gigachat_model}, область {settings.gigachat_scope}")
    phrases = [" ".join(argv)] if argv else list(PHRASES)
    parsed = 0
    for phrase in phrases:
        with tempfile.TemporaryDirectory() as tmp:
            site = TzSite(Path(tmp), provider=build(settings), now=NOW, isolated=False,
                          HW_TZ_DATA_DIR="work/tz/data-v2", HW_TZ_CLOUD_MODEL=True)  # fmt: skip
            started = time.perf_counter()
            reply = site.chat(phrase)
            took = time.perf_counter() - started
            brief, problem = "", ""
            for row in site.journal_text().splitlines():
                event = json.loads(row)
                if event.get("tool") != "understand":
                    continue
                said = str(event.get("result_brief") or "")
                if said.startswith("разбор просьбы: ") and event.get("event") == "verification":
                    brief = said.removeprefix("разбор просьбы: ")
                elif event.get("status") == "warning":
                    problem = f"{event.get('error_code')}: {said}"
            parsed += bool(brief)
            lines = [x for x in str(reply.get("summary") or "").splitlines() if x.strip()][:3]
            print(f"\n«{phrase}» — {took:.1f} с")
            print(f"   разбор: {brief or 'НЕТ — ' + (problem or 'разбор не вызывался')}")
            for line in lines:
                print(f"   | {line[:150]}")
    print(f"\nРазобрано по форме: {parsed} из {len(phrases)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
