"""Разговор с помощником на банке из ТЗ прямо в окне PowerShell — без сайта и без серверов.

Банк — имитация API организаторов на их данных (work/tz/data), помощник отвечает встроенными правилами: данные банка
никуда не уходят. Всё живёт в одном процессе; закрыл окно — созданные документы пропали.

    py scripts\\tz_chat.py                      выбрать клиента и писать фразы
    py scripts\\tz_chat.py --client 2000000022  сразу войти клиентом
    py scripts\\tz_chat.py --say "Сколько у меня денег?" --say "почему ты так решил?"   без вопросов, для проверки

В разговоре: цифра — нажать кнопку с этим номером; «код» — подписать подготовленный документ кодом из «телефона»;
«сбой документы 500» (или: клиент, остаток, контрагенты, создать, заполнить, подписать; режимы 500, пусто, долго, нет) —
включить сбой в банке; «запросы» — что помощник спрашивал у банка; «выход» — закончить.
"""

# ruff: noqa: E501  — длинные строки: подсказки человеку

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("AGENT_LLM_PROVIDER", "stub")  # разговор в окне — всегда без внешней модели
os.environ.setdefault("HW_TESTING", "1")  # всё в одном процессе: соседних сервисов и сети нет

ENDPOINTS = {"клиент": "client", "остаток": "balance", "контрагенты": "counterparties", "документы": "documents",
             "создать": "create", "заполнить": "fill", "подписать": "sign"}  # fmt: skip
MODES = {"500": "500", "пусто": "empty", "долго": "slow", "нет": None}


def show(r: dict) -> None:
    print("\nПомощник:", r["summary"].replace("\n", "\n          "))
    for n, o in enumerate(r.get("options") or [], start=1):
        print(f"   [{n}] {o['label']}")
    if r.get("pending_action"):
        print(f"   Документ № {r['pending_action']['document_number']} ждёт подтверждения: напишите «да», «нет» или «код».")
    steps = [s["title"] for s in r.get("steps") or [] if s.get("title")]
    if steps:
        print("   Шаги:", " → ".join(steps))


def main() -> int:
    parser = argparse.ArgumentParser(description="Разговор с помощником на банке из ТЗ в окне PowerShell")
    parser.add_argument("--client", type=int, default=0)
    parser.add_argument("--say", action="append", default=[], help="фраза; можно несколько — тогда вопросов не будет")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    from apps.agent.tests.tz_site import HAVE_DATA, TzSite

    if not HAVE_DATA:
        print("Нет файлов организаторов в work/tz/data — банк из ТЗ собрать не из чего.")
        return 1
    scripted = list(args.say)
    with tempfile.TemporaryDirectory(dir=str(ROOT / ".cache") if (ROOT / ".cache").is_dir() else None,
                                     ignore_cleanup_errors=True) as tmp:  # fmt: skip
        site = TzSite(Path(tmp), now=None)  # часы настоящие
        with site.http:
            clients = site.bank.client_list()
            client = args.client or (clients[0]["id"] if scripted else 0)
            if not client:
                print("Клиенты банка из ТЗ:")
                for n, c in enumerate(clients, start=1):
                    print(f"  [{n}] {c['id']} — {c['name']} (счетов: {c['accounts']}, платежей: {c['documents']})")
                pick = input("Номер клиента в списке: ").strip()
                client = clients[int(pick) - 1]["id"] if pick.isdigit() and 1 <= int(pick) <= len(clients) else clients[0]["id"]
            name = next(c["name"] for c in clients if c["id"] == client)
            print(f"\nВы вошли как {name} ({client}). Модель: встроенные правила. Данные банка не покидают контур.")
            sid, last = None, None
            while True:
                if scripted:
                    said = scripted.pop(0)
                    print("\nВы:", said)
                elif args.say:
                    break
                else:
                    try:
                        said = input("\nВы: ").strip()
                    except EOFError:
                        break
                low = said.lower()
                if low in ("выход", "exit", "quit"):
                    break
                if not said:
                    continue
                if low == "запросы":
                    for x in site.bank_requests()[-15:]:
                        print(f"   {x['method']} {x['path']} → {x['status']}, {x['ms']} мс, X-Request-ID {x['requestId']}")
                    continue
                if low.startswith("сбой"):
                    parts = low.split()
                    if len(parts) == 3 and parts[1] in ENDPOINTS and parts[2] in MODES:
                        site.fault(ENDPOINTS[parts[1]], MODES[parts[2]])
                        print(f"   Сбой «{parts[2]}» на запросе «{parts[1]}» — установлен.")
                    else:
                        print("   Так: сбой документы 500. Запросы:", ", ".join(ENDPOINTS), "| режимы:", ", ".join(MODES))
                    continue
                if low == "код":
                    card = (last or {}).get("pending_action")
                    if not card:
                        print("   Подписывать нечего: документа на подтверждении нет.")
                        continue
                    asked = site.request_code(card["document_id"], card["fingerprint"], client)
                    if asked.status_code != 200:
                        print("   Банк не выдал код:", asked.json().get("error", {}).get("what", asked.status_code))
                        continue
                    code = site.last_code(client)
                    print(f"   На «телефон» пришёл код {code}. Подписываю им документ № {card['document_number']}…")
                    done = site.sign(card["document_id"], card["fingerprint"], asked.json()["challenge_id"], code, client)
                    status = done.json().get("status") if done.status_code == 200 else done.json()
                    print("   Статус документа в банке:", status)
                    continue
                options = (last or {}).get("options") or []
                if said.isdigit() and 1 <= int(said) <= len(options):
                    r = site.chat("", client_id=client, session_id=sid, option_id=options[int(said) - 1]["id"])
                else:
                    r = site.chat(said, client_id=client, session_id=sid)
                sid, last = r["session_id"], r
                show(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
