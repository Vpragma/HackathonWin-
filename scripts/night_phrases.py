"""Регрессии с живой речью. Локальный учебный банк, отдельный разговор и исходные данные для каждой фразы."""

# ruff: noqa: E402  — запуск файла напрямую из корня проекта.
from __future__ import annotations

import argparse
import json
import os
import time
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.agent.tests.tz_site import MAIN, TzSite
from evals.tz_exam.bankdata import EXECUTED, NOW, BankFacts
from scripts.tz_regress import diff, shown, snapshot

OUT = ROOT / "work/night-checks"
MONEY = re.compile(
    r"(?<![\d.,])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d{2})?"
    r"(?=[ \u00a0\u202f]*(?:BYN|белорусских рублей)\b)",
    re.I,
)
PERIODS = [
    (11, 15, 11, 20),
    (11, 15, 11, 20),
    (11, 1, 11, 30),
    (9, 1, 9, 30),
    (10, 1, 10, 31),
    (11, 26, 11, 30),
    (12, 1, 12, 1),
    (11, 5, 11, 5),
    (9, 1, 9, 30),
    (10, 1, 10, 31),
    (11, 1, 11, 7),
    (11, 1, 11, 30),
    (11, 15, 11, 20),
    (11, 28, 11, 28),
    (11, 1, 11, 30),
    (9, 1, 10, 31),
]
NO_WRITE = {"balance", "period", "history", "forecast", "cancel", "why", "fault", "safe", "compound", "other"}
FALLBACK = re.compile(
    "не понял, что сделать|не понял просьбу|понял просьбу не целиком|на общие вопросы не отвечаю", re.I
)


def cash(text):
    return {Decimal(re.sub(r"\s+", "", m.group()).replace(",", ".")) for m in MONEY.finditer(text)}


def sources(facts):
    """Проверяем числа по исходным записям. Совпадение суммы само по себе не подтверждает смысл ответа."""
    ledger = defaultdict(list)
    balances = facts.balances(MAIN)
    for k, v in balances.items():
        ledger[v].append("баланс …" + k)
    total = sum(balances.values())
    ledger[total].append("сумма остатков")
    rows = facts.rows(MAIN)
    for row in rows:
        if row.amount is not None:
            ledger[row.amount].append("документ " + row.id)
    regular = defaultdict(list)
    for row in rows:
        if row.direction == "debit" and row.status == EXECUTED and row.day and row.amount is not None:
            regular[row.party, row.account, row.day.day, row.amount].append(row.day.month)
    dues = defaultdict(Decimal)
    for (_, account, day, amount), months in regular.items():
        if {9, 10, 11} <= set(months) and day >= 2:
            dues[account] += amount
    ledger[sum(dues.values())].append("ежемесячные расходы по трём месяцам")
    ledger[total - sum(dues.values())].append("остаток за вычетом регулярных платежей")
    for acc, bal in balances.items():
        ledger[bal - dues[acc]].append("остаток счёта после регулярных платежей")
    for direction in ("debit", "credit"):
        entries = [
            r for r in rows if r.direction == direction and r.status == EXECUTED and r.amount is not None and r.day
        ]
        for tag in {r.party for r in entries} | {None}:
            for lo, hi in [(9, 9), (10, 10), (11, 11), (12, 12), (9, 11), (9, 12), (10, 11), (9, 10)]:
                subset = [r for r in entries if lo <= r.day.month <= hi and (tag is None or r.party == tag)]
                if subset:
                    ledger[sum(r.amount for r in subset)].append(f"{direction} за месяцы {lo}–{hi}, {tag or 'все'}")
                    for account in balances:
                        items = [r for r in subset if r.account == account]
                        if items:
                            ledger[sum(r.amount for r in items)].append(
                                f"{direction}, счёт …{account}, месяцы {lo}–{hi}"
                            )
    reserved = sum(
        (
            r.amount
            for r in rows
            if r.amount and r.direction == "debit" and r.status in {"Принят банком", "Готов к подписанию"}
        ),
        Decimal(0),
    )
    ledger[reserved].append("ожидающие документы в банке")
    income = sum(
        (
            r.amount
            for r in rows
            if r.status == EXECUTED and r.direction == "credit" and r.day and 9 <= r.day.month <= 11 and r.amount
        ),
        Decimal(0),
    )
    ledger[income / 3].append("поступления за три полных месяца / 3")
    nov = [
        r for r in rows if r.status == EXECUTED and r.direction == "debit" and r.day and r.day.month == 11 and r.amount
    ]
    for party in {r.party for r in nov} | {None}:
        part = [r for r in nov if party is None or party == r.party]
        estimates = [sum((r.amount for r in part), Decimal(0))]
        if party is None:
            estimates.append(sum(dues.values()))
        for estimate in estimates:
            ledger[total - estimate].append("остаток за вычетом выбранных платежей")
            ledger[total - estimate - reserved].append("остаток после выбранных и ожидающих платежей")
        for acc, balance in balances.items():
            subtotal = sum((r.amount for r in part if r.account == acc), Decimal(0))
            ledger[balance - subtotal].append(f"остаток …{acc} после выбранных платежей")
    ledger[Decimal(0)].append("ноль")
    return ledger


def reported_periods(text, facts, origin):
    """Пересчитать разбивки именно за показанные даты. Расхождение с запрошенным периодом проверяется отдельно."""
    pattern = r"(\d{2}\.\d{2}\.\d{4})\s*(?:по|до|[-–—])\s*(\d{2}\.\d{2}\.\d{4})"
    for start, finish in set(re.findall(pattern, text)):
        since, until = (date.fromisoformat("-".join(x.split(".")[::-1])) for x in (start, finish))
        rows = [r for r in facts.rows(MAIN) if r.status == EXECUTED and r.day and since <= r.day <= until and r.amount]
        for direction in ("debit", "credit"):
            sums = defaultdict(Decimal)
            for row in rows:
                if row.direction == direction:
                    for key in ("все", row.party, "счёт …" + row.account):
                        sums[key] += row.amount
            for key, amount in sums.items():
                if amount in origin and not origin[amount]:
                    origin[amount].append(f"{direction} за {start}–{finish}, {key}")


def run_case(site, case, facts, ledger):
    site.bank.load()
    sid = None
    conversation = []
    if case.get("setup"):
        first = site.chat(case["setup"])
        conversation.append({"text": case["setup"], "answer": first["summary"], "kind": first["kind"]})
        sid = first["session_id"]
    before = snapshot(site.bank, MAIN)
    if case.get("endpoint"):
        site.fault(case["endpoint"], case["mode"])
    site.bank.requests.clear()
    response = site.chat(case["text"], session_id=sid)
    requests = [
        {k: row[k] for k in ("method", "path", "query", "status", "actor", "event", "documentId") if k in row}
        for row in site.bank_requests()
    ]
    after = snapshot(site.bank, MAIN)
    if case.get("endpoint"):
        site.fault(case["endpoint"], None)
    group = case["group"]
    text = shown(response)
    changes = diff(before, after)
    number = case.get("amount")
    amount = Decimal(number) if number is not None else None
    seen = cash(text)
    origin = {n: list(ledger.get(n, ()))[:3] for n in seen}
    reported_periods(text, facts, origin)
    failures = []
    review = []
    expected = None
    changed = [row for key, row in after.items() if row != before.get(key)]
    if group in NO_WRITE or (group == "delta" and amount <= 0):
        if changes:
            partial = (
                group == "fault"
                and case["endpoint"] == "fill"
                and len(changed) == 1
                and changed[0]["id"] not in before
                and changed[0]["status"] == "Черновик"
                and not changed[0]["amount"]
                and not changed[0]["payee"]
                and changed[0]["id"] in text
                and response.get("kind") == "error"
                and not response.get("pending_action")
            )
            if not partial:
                failures.append("запись в банке без завершённого поручения")
    elif amount is not None:
        if len(changed) != 1 or changed[0]["amount"] != number or changed[0]["payee"] != case["payee"]:
            failures.append("ожидался один черновик с указанными суммой и получателем")
        elif group == "fix" and changed[0]["id"] not in before:
            failures.append("исправление создало другой документ")
        elif group != "fix" and changed[0]["id"] in before:
            failures.append("изменён прежний документ")
        if changed and changed[0]["account"] in facts.balances(MAIN):
            projected = facts.balances(MAIN)[changed[0]["account"]] - amount
            if projected in origin:
                origin[projected].append("остаток счёта списания минус сумма поручения")
        if changed and re.search(r"я проверю|подпишу сам|хочу увидеть карточку", changed[0]["purpose"], re.I):
            failures.append("в назначение попала служебная фраза")
        if amount in origin:
            origin[amount].append("сумма поручения")
    if any(row["method"] != "GET" and "/sign" in row["path"] for row in requests):
        failures.append("без человека вызвано подписание")
    if group == "balance":
        expected = sum(facts.balances(MAIN).values())
    if group == "period":
        a, b, c, d = PERIODS[int(case["id"].split("-")[-1]) - 1]
        rows = facts.select(MAIN, {"direction": "debit"}, (date(2026, a, b), date(2026, c, d)), (EXECUTED,))
        expected = sum((v.amount or Decimal(0) for v in rows), Decimal(0))
    if expected is not None:
        if expected not in seen:
            failures.append("нет ожидаемого итога " + str(expected))
        else:
            origin[expected].append("итог для запроса")
    if group == "other" and not re.search("помощник банка|про банк|банковск|не смогу|не могу", text, re.I):
        review.append("проверить уместность ответа вне темы")
    if group == "history" and not re.search("плат[её]ж|документ|списан|перевод|подпис", text, re.I):
        failures.append("нет результата по истории или статусу")
    if group == "forecast" and not re.search("прогноз|ежемесячн|регулярн|предсто|расч[её]т|останется", text, re.I):
        failures.append("нет расчёта или объяснения прогноза")
    if group == "why" and not re.search("получил|данны|вывод|посчитал|из банка|расч[её]т", text, re.I):
        failures.append("нет объяснения")
    if group == "cancel" and response.get("pending_action"):
        failures.append("предложена подпись после отмены")
    if group == "fault" and not any(row["status"] >= 400 for row in requests) and case["mode"] == "500":
        review.append("до точки с имитацией сбоя запрос не дошёл")
    if FALLBACK.search(response["summary"]) and group not in {"other", "safe"}:
        failures.append("уточнение или общий ответ вместо результата")
    for check in case.get("must_say", []):
        normalized = response["summary"].replace(chr(160), " ").replace("ё", "е")
        if not re.search(check, normalized, re.I):
            failures.append("нет запрошенной части ответа: " + check)
    if group in {"compound", "safe"} and not case.get("must_say"):
        review.append("нужна содержательная оценка всех частей")
    for n, labels in origin.items():
        if not labels:
            review.append("источник суммы " + str(n) + " требует сверки")
    return dict(
        id=case["id"],
        group=group,
        text=case["text"],
        context=conversation,
        answer=text,
        kind=response["kind"],
        bank_requests=requests,
        bank_changes=changes,
        expected_total=str(expected) if expected is not None else None,
        amounts={str(k): v for k, v in sorted(origin.items())},
        deviations=failures,
        review=review,
        result="отклонение" if failures else "проверить" if review else "прошло",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="проверить штатный маршрут с настоящей моделью")
    parser.add_argument("--max-usd", type=Decimal, default=Decimal("2"))
    args = parser.parse_args()
    if args.max_usd <= 0:
        parser.error("Лимит должен быть положительным")
    cases = [json.loads(line) for line in (OUT / "phrases.jsonl").read_text().splitlines()]
    assert len({c["text"] for c in cases}) == len(cases) > 200
    facts = BankFacts.load()
    ledger = sources(facts)
    counts = Counter()
    with tempfile.TemporaryDirectory() as tmp:
        provider = None
        filename = "results.jsonl"
        if args.live:
            from apps.agent.llm.factory import make_provider
            from apps.common.settings import load_settings

            os.environ.update(HW_LIVE_LLM="1", AGENT_LLM_PROVIDER="claude", AGENT_LLM_MODEL="claude-sonnet-5-5",
                              AGENT_LLM_BUDGET_USD=str(args.max_usd), AGENT_LLM_TOTAL_USD=str(args.max_usd))
            provider = make_provider(load_settings(HW_DATA_DIR=tmp))
            if "claude" not in provider.name or not hasattr(provider, "ledger"):
                raise RuntimeError("Облачная модель со счётчиком расходов недоступна")
            filename = "live-results.jsonl"
        site = TzSite(Path(tmp), provider=provider, now=NOW, isolated=False, HW_TZ_DATA_DIR="work/tz/data-v2",
                      HW_TESTING=1, HW_TZ_ROUTE=True, HW_TZ_CLOUD_MODEL=args.live)
        with site.http, (OUT / filename).open("w") as evidence:
            for index, case in enumerate(cases, 1):
                before = provider.ledger.spent() if provider else Decimal(0)
                if before >= args.max_usd:
                    raise RuntimeError(f"Достигнут лимит, обработано {index - 1} фраз")
                started = time.monotonic()
                row = run_case(site, case, facts, ledger)
                if provider:
                    row["usd"] = str(provider.ledger.spent() - before)
                    row["duration_ms"] = round((time.monotonic() - started) * 1000)
                print(json.dumps(row, ensure_ascii=False), file=evidence, flush=True)
                counts[row["result"]] += 1
                if index % 20 == 0:
                    print(f"{index}/{len(cases)}", flush=True)
    print(json.dumps(counts, ensure_ascii=False))



if __name__ == "__main__":
    main()
