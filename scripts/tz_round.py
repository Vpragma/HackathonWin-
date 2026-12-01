"""Один круг проверки помощника на банке из ТЗ — на той модели, которая сейчас настроена (запасные модели).

Круг — это фразы приёмки своими словами (apps/agent/tests/test_tz_phrases.py) и десяток трудных фраз, которые код не
узнаёт и которые достаются модели. Итог: сколько фраз дошло до нужной операции, сколько ответов дала модель, время.

    py scripts\\tz_round.py                 встроенные правила (без модели) — точка отсчёта
    py scripts\\tz_round.py --live          модель из .env: местная (AGENT_LLM_PROVIDER=openai_compat, адрес 127.0.0.1…)
                                            или GigaChat (AGENT_LLM_PROVIDER=gigachat и ключ)

Внешняя модель (GigaChat, Claude) для банка из ТЗ закрыта кодом: круг на ней пойдёт только с HW_TZ_CLOUD_MODEL=1 —
эту строку ставит человек после разрешения организаторов. Без неё скрипт так и скажет и посчитает круг на правилах.
Данные — файлы организаторов (work/tz/data); всё в одном процессе, серверы не нужны. Отчёт — evals/reports/tz-round-*.json.
"""

# ruff: noqa: E501  — длинные строки: фразы и подсказки человеку

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)

# Фразы, которых маршрут кода не узнаёт: что с ними сделает модель (или встроенные правила) — видно в отчёте.
HARD = [
    "что по деньгам?",
    "глянь, сколько я отправил альфе в прошлом месяце",
    "мне надо рассчитаться с бетой как обычно",
    "деньги на счету есть?",
    "кому я платил в ноябре?",
    "какой платёж был самым крупным?",
    "сделай всё как в прошлый раз для гаммы",
    "а на аренду в декабре хватит?",
    "напомни, за что я платил альфе",
    "закинь бете пятьсот рублей за консультацию",
]


def last_op(r: dict) -> str:
    done = [s["operation"] for s in r.get("steps") or []]
    return done[-1] if done else ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Круг проверки на банке из ТЗ на настроенной модели")
    parser.add_argument("--live", action="store_true", help="звать модель из .env (иначе — встроенные правила)")
    parser.add_argument("--name", default="", help="имя отчёта: evals/reports/tz-round-<имя>.json")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    os.environ["HW_TESTING"] = "1"
    if args.live:
        os.environ["HW_LIVE_LLM"] = "1"
    else:
        os.environ["AGENT_LLM_PROVIDER"] = "stub"

    from apps.agent.llm import contour
    from apps.agent.llm.factory import make_provider
    from apps.agent.tests import test_tz_phrases as corpus
    from apps.agent.tests.tz_site import HAVE_DATA, TzSite
    from apps.common.settings import load_settings

    if not HAVE_DATA:
        print("Нет файлов организаторов в work/tz/data — круг собрать не из чего.")
        return 1
    settings = load_settings()
    provider = make_provider(settings)
    inside = contour.in_contour(provider)
    used, swapped = contour.provider_for(settings, "tz", provider, None)
    print(f"Модель по настройкам: {provider.name}; в контуре: {'да' if inside else 'нет'}.")
    if swapped:
        print("Эта модель внешняя, а данные банка из ТЗ наружу не уходят: круг идёт на встроенных правилах.")
        print("Разрешили организаторы — поставьте HW_TZ_CLOUD_MODEL=1 и запустите снова.")

    checks = [
        ("остатки", corpus.MONEY, lambda r: last_op(r) == "tz_money"),
        ("последний платёж", corpus.LATEST, lambda r: last_op(r) == "tz_payments" and r["summary"].startswith("Последний платёж")),
        ("платежи списком", corpus.LISTED, lambda r: last_op(r) == "tz_payments"),
        ("сколько заплатил", corpus.TOTAL, lambda r: last_op(r) == "tz_payments" and "платежей —" in r["summary"]),
        ("повтор платежа", corpus.REPEAT, lambda r: r["kind"] == "confirmation_required"),
        ("хватит ли денег", corpus.FORECAST, lambda r: last_op(r) == "tz_forecast" and not r.get("pending_action")),
        ("новый платёж", corpus.PAY, lambda r: r["kind"] == "confirmation_required"),
        ("неполная просьба", corpus.VAGUE, lambda r: r["kind"] == "clarification"),
    ]
    rows: list[dict] = []
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=str(ROOT / ".cache") if (ROOT / ".cache").is_dir() else None,
                                     ignore_cleanup_errors=True) as tmp:  # fmt: skip
        site = TzSite(Path(tmp), provider=provider)
        with site.http:
            for group, phrases, good in checks:
                for phrase in phrases:
                    t0 = time.perf_counter()
                    r = site.chat(phrase)
                    ok = bool(good(r))
                    rows.append({"group": group, "phrase": phrase, "ok": ok, "kind": r["kind"], "operation": last_op(r),
                                 "model": r.get("model"), "ms": int((time.perf_counter() - t0) * 1000),
                                 "summary": r["summary"][:160]})  # fmt: skip
                    if r.get("pending_action"):  # черновик убрать: следующая фраза — с чистого листа
                        site.chat("нет", session_id=r["session_id"])
                        site.chat("", session_id=r["session_id"], option_id="o2")
            for phrase in HARD:
                t0 = time.perf_counter()
                r = site.chat(phrase)
                rows.append({"group": "трудные", "phrase": phrase, "ok": None, "kind": r["kind"], "operation": last_op(r),
                             "model": r.get("model"), "ms": int((time.perf_counter() - t0) * 1000),
                             "summary": r["summary"][:160]})  # fmt: skip
                if r.get("pending_action"):
                    site.chat("нет", session_id=r["session_id"])
                    site.chat("", session_id=r["session_id"], option_id="o2")
    total = [x for x in rows if x["ok"] is not None]
    passed = sum(1 for x in total if x["ok"])
    by_model = sum(1 for x in rows if x["model"] and not str(x["model"]).startswith("stub"))
    slow = sorted(x["ms"] for x in rows)
    print(f"\nФраз приёмки: {passed} из {len(total)}. Ответов модели: {by_model} из {len(rows)}. "
          f"Время ответа: половина — до {slow[len(slow) // 2]} мс, самый долгий — {slow[-1]} мс. Всего {time.perf_counter() - started:.0f} с.")  # fmt: skip
    for group in dict.fromkeys(x["group"] for x in total):
        part = [x for x in total if x["group"] == group]
        print(f"  {group}: {sum(1 for x in part if x['ok'])} из {len(part)}")
    for x in total:
        if not x["ok"]:
            print(f"  НЕ ТО: «{x['phrase']}» → {x['kind']}, операция {x['operation'] or '—'}: {x['summary']}")
    print("\nТрудные фразы (без оценки — посмотреть глазами):")
    for x in rows:
        if x["ok"] is None:
            print(f"  «{x['phrase']}» → {x['kind']}, {x['operation'] or 'без операции'}, {x['model']}: {x['summary'].splitlines()[0]}")
    name = args.name or (str(getattr(used, "name", "stub")).replace(":", "-").replace("/", "-"))
    report = ROOT / "evals" / "reports" / f"tz-round-{name}.json"
    report.write_text(json.dumps({"model": getattr(used, "name", ""), "in_contour": inside, "passed": passed,
                                  "total": len(total), "by_model": by_model, "rows": rows}, ensure_ascii=False, indent=1),
                      encoding="utf-8")  # fmt: skip
    print(f"\nОтчёт: {report.relative_to(ROOT)}")
    return 0 if passed == len(total) else 2


if __name__ == "__main__":
    raise SystemExit(main())
