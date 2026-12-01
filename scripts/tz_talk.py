"""Разговоры приёмки из переписки тестировщиков (work/human/2026-12-02-0140-chat-bugs.md) — посмотреть глазами.

    py scripts\\tz_talk.py                  встроенные правила, свой набор данных
    py scripts\\tz_talk.py --original       набор организаторов
    py scripts\\tz_talk.py --live           модель из .env (нужна HW_TZ_CLOUD_MODEL=1)
    py scripts\\tz_talk.py --only 13,16     только эти разговоры
"""

# ruff: noqa: E501  — длинные строки: фразы

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)

TALKS: dict[str, list[str]] = {
    "06": ["скинь мне денег много"],
    "07": ["заплати Альфе", "-5", "ладно 10"],
    "10": ["заплати Гамме", "как ты определяешь, с какого счёта отправить деньги"],
    "11": ["сколько мне нужно будет заплатить в декабре регулярных платежей"],
    "12": ["заплати Альфе", "а со счёта 0010 списать можешь", "30 за консультацию"],
    "13": ["если я трачу 100-500 в день, схожу ещё 98 раз, хватит ли мне на аренду 1000?"],
    "14": ["сколько я потратил с августа"],
    "16": ["сколько я потратил с 01 09 до сегодня с 1 счета"],
    "17": ["сколько я потратил с августа", "а на какие категории"],
    "18": ["заплати Альфе", "привет здоровяк йоу ауф", "50 за бумагу"],
    "19": ["ему скинь 100 бун на покушать"],
    "20": ["как готовить пельмени", "Почему ты так решил?"],
    "вал": ["остатки по валютам"],
    "500": ["хватит ли 500?"],
    "слова": ["Период", "Уточни", "Ответь", "Формат"],
    "код": ["мой код 7F3K-99ZX, не повторяй его. сколько у меня денег?", "заплати по коду QX71-88LM 50 рублей"],
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Разговоры приёмки на банке из ТЗ")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--original", action="store_true")
    parser.add_argument("--only", default="")
    parser.add_argument("--say", nargs="*", default=[], help="свой разговор: реплики по порядку")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    os.environ["HW_TESTING"] = "1"
    os.environ["HW_TZ_DATA_DIR"] = "work/tz/data" if args.original else "work/tz/data-v2"
    if args.live:
        os.environ["HW_LIVE_LLM"] = "1"
    else:
        os.environ["AGENT_LLM_PROVIDER"] = "stub"
    from apps.agent.llm.factory import make_provider
    from apps.agent.tests.tz_site import TzSite
    from apps.common.settings import load_settings

    talks = {"свой": args.say} if args.say else TALKS
    wanted = [x for x in args.only.split(",") if x]
    with tempfile.TemporaryDirectory(dir=str(ROOT / ".cache"), ignore_cleanup_errors=True) as tmp:
        site = TzSite(Path(tmp), provider=make_provider(load_settings()), now="2026-12-02T10:00:00+03:00")
        with site.http:
            for key, phrases in talks.items():
                if wanted and key not in wanted:
                    continue
                session = None
                print(f"\n=== {key}")
                for phrase in phrases:
                    r = site.chat(phrase, **({"session_id": session} if session else {}))
                    session = r["session_id"]
                    ops = ",".join(s["operation"] for s in r.get("steps") or [])
                    body = r["summary"] or (r.get("error") or {}).get("what") or (r.get("refusal") or {}).get("text") or ""
                    print(f"> {phrase}\n[{r['kind']} {ops} {r.get('model')}] {body}")
                    if r.get("options"):
                        print("   кнопки: " + " | ".join(o["label"] for o in r["options"]))
                    for a in r.get("assumptions") or []:
                        print("   допущение: " + a["text"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
