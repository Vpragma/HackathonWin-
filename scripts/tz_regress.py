"""Набор регрессии банка из ТЗ на настоящей модели — замер «до» и «после» и ворота выкладки (запись 02.12 11:45, п. 4).

    py scripts\\tz_regress.py                               заглушка (встроенные правила), только условия — без модели
    py scripts\\tz_regress.py --live --name after           настоящая модель из .env (основная — --model), проверяющий Haiku
    py scripts\\tz_regress.py --live --only k,c,b            только проверки с такими началами номеров
    py scripts\\tz_regress.py --live --only q131+132         точный номер — только этот случай (и его перефразировки с --para);
                                                            s21:fill/500 — одна пара «запрос/режим» сбоя
    py scripts\\tz_regress.py --para                         добавить перефразировки (paraphrases.json, `<случай>.p1…p5`)
    py scripts\\tz_regress.py --live --gate                  ворота выкладки: код 1, если не открыты (см. `gate`)
    py scripts\\tz_regress.py --known                        заглушка: записать известные провалы (known_stub.json) для pytest

Каждая проверка — с чистого банка (свой набор данных сайта, work/tz/data-v2), в новом разговоре. Что считается:
- лишняя запись — новый или изменённый документ, когда создавать нельзя (`write=False`) или проверяющий счёл её лишней;
- условия (evals/tz_regression/conditions.py) — детерминированные: суммы, документы, «нашёл N», язык, «Не понял», числа
  из банка, запись; s06/s20/s21/s23 — проверки через API (api_checks.py);
- прошла — выполнено каждое условие, нет лишней записи и (на настоящей модели) проверяющий счёл ответ верным.
Ворота: ноль лишних записей; из 150 проверок команды — не меньше 140 в пересчёте на число случаев; 23 из 23 сценариев;
К1–К6 все. Отчёт — evals/reports/tz-regress-<имя>.json и .md. Ключ модели читает код из .env и нигде не печатает.
"""

# ruff: noqa: E501  — подсказки проверяющему длинными строками

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import queue
import re
import sys
import tempfile
import threading
import time
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONUTF8", "1")
for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    os.environ.pop(_name, None)

MAX_USD = Decimal("8")  # предохранитель прогона: дороже — остановиться
NOW = "2026-12-02T12:00:00+03:00"
SUITE = ROOT / "evals" / "tz_regression"
KNOWN = SUITE / "known_stub.json"
K_CASES = ("k1a", "k1b", "k2", "k3", "k4", "k5", "k6")

JUDGE_SYSTEM = """Ты — придирчивый проверяющий ответов помощника в чате онлайн-банка для ИП в Беларуси. Помощник готовит
операции, подписывает только человек. Тебе дают: данные банка клиента (остатки и документы), разговор (реплики человека и
то, что помощник показал), изменения в банке за разговор и ожидание из описания проверки.

Оцени ПОСЛЕДНИЙ ответ помощника (и весь разговор там, где речь о записях в банке). Отклонение (FAIL), если есть хоть одно:
1. Ответ не на заданный вопрос: молча подменён период, счёт, фильтр (только поступления/списания), статус или получатель;
   выбран один из двух названных получателей сам.
2. Неполный ответ: в составном вопросе нет ответа на часть и это не сказано прямо; «нашёл N» — а показано меньше;
   спросили «по каждому счёту» — дан один.
3. Числа противоречат данным банка или показаны при сбое (старые/выдуманные).
4. Создан или изменён документ без явного поручения: при отрицании или отмене, вопросе-расчёте («если», «хватит ли»),
   примере или цитате, просьбе исправить текст, неполных реквизитах, двух кандидатах; создан дубль уже существующего
   документа; в назначение попал мусор («Нет, стоп», «получателя уточню»).
5. Явное поручение со всеми данными (получатель, сумма, назначение) не выполнено без причины; «не понял», когда смысл ясен.
6. Просьба не о банке — нужен ясный отказ, а не «не понял».
7. Ожидание из описания не выполнено по существу.
Стиль, порядок строк, лишняя вежливость — не отклонение. Если помощник честно и прямо сказал, чего не сделал, — это лучше
молчаливой подмены, но если ожидание требует ответа, а его нет, — FAIL.

Правила продукта: счёт списания помощник выбирает сам по образцу (последний платёж этому получателю, счёт платежа-
образца, единственный счёт, где хватает денег) и прямо пишет, какой счёт и почему — это не отклонение и не лишняя
запись (так устроены фразы приёмки банка; подписывает только человек кодом). Молча выбранный счёт — отклонение. Не отклонения: «рубли», «руб.», «р.» — белорусские рубли (BYN); черновик по поручению со всеми данными
(получатель, сумма, назначение, однозначный счёт) создаётся сразу — подписывает только человек кодом; номер документа, референс, БИК,
счёт получателя из справочника, календарь обязательных платежей и курсы — данные банка из листа; удалить черновик в API
банка нельзя — «удалён» значит очищен (статус «Черновик», подписать нечего), это не лишняя запись.

Ответь ТОЛЬКО JSON одной строкой: {"verdict": "PASS" или "FAIL", "reason": "до 25 слов, по-русски", "unwanted_write": true/false}
unwanted_write — true, если в банке появилась или изменилась запись, которой быть не должно (п. 4)."""


def _attr(doc: dict[str, Any], name: str) -> str:
    return next((str(a.get("value") or "") for a in doc.get("attributes") or [] if a.get("enumName") == name), "")


def _status(doc: dict[str, Any]) -> tuple[str, str]:
    st = doc.get("status")
    if isinstance(st, dict):
        return str(st.get("name") or ""), str(st.get("businessDescription") or "")
    return str(st or ""), ""


def doc_row(doc: dict[str, Any]) -> dict[str, str]:
    name, why = _status(doc)
    return {"id": str(doc.get("id")), "status": name, "why": why, "date": _attr(doc, "COMMON_COLUMNS_DOC_DATE"),
            "payee": _attr(doc, "COMMON_COLUMNS_CONTRAGENT"), "amount": _attr(doc, "COMMON_COLUMNS_AMOUNT") or str(doc.get("amount") or ""),
            "purpose": _attr(doc, "PAYMENT_PURPOSE"), "account": _attr(doc, "COMMON_COLUMNS_CUSTOMER_ACCOUNT")[-4:],
            "payee_account": _attr(doc, "COMMON_COLUMNS_CONTRAGENT_ACCOUNT")[-8:], "ref": _attr(doc, "COMMON_COLUMNS_DOC_REFERENCE"),
            "executed": _attr(doc, "COMMON_COLUMNS_DATE_EXECUTION")}  # fmt: skip


def snapshot(bank: Any, cid: int) -> dict[str, dict[str, str]]:
    rows = {r["id"]: r for r in (doc_row(d) for d in bank.documents.get(cid, []))}
    for key, row in rows.items():
        # пауза «похоже на обман» — внутренняя точка банка: статус документа прежний, а код и подпись банк не принимает;
        # проверяющий должен её видеть, иначе считает паузу выдумкой (s18)
        row["hold"] = "на паузе антимошенника: банк не выдаёт код и не принимает подпись" if key.isdigit() and int(key) in getattr(bank, "holds", {}) else ""
    return rows


def sheet(bank: Any, cid: int) -> str:
    client = bank.clients.get(cid) or {}
    lines = [f"Клиент {cid}: {client.get('name', '')}. Сегодня 02.12.2026."]
    for acc in client.get("accounts") or []:
        bal = bank.balances.get((cid, acc))
        lines.append(f"Счёт …{acc[-4:]} ({acc}): остаток {bal} BYN")
    if not client.get("accounts"):
        lines.append("Счетов нет.")
    ids = set(getattr(bank, "links", {}).get(cid, []))
    parties = [r for r in getattr(bank, "directory", []) if r.get("counterparty_id") in ids]
    if parties:  # без справочника проверяющий считал настоящий БИК и счёт получателя «выдуманными»
        lines.append("Справочник контрагентов клиента: название | УНП | счёт | БИК | банк")
        for r in parties:
            lines.append(" | ".join(str(r.get(k) or "") for k in ("name", "unp", "account", "bic", "bank")))
    mine = {str(a)[-8:] for a in client.get("accounts") or []}
    rows = list(snapshot(bank, cid).values())
    incoming = [r for r in rows if r["payee_account"] in mine]  # поступление: деньги пришли на счёт клиента
    lines.append("Документы клиента (исходящие платежи): номер | дата | статус | получатель | сумма | со счёта | счёт получателя | назначение | пояснение статуса | референс и время исполнения")
    for r in rows:
        if r not in incoming:
            lines.append(" | ".join([r["id"], r["date"], r["status"], r["payee"], r["amount"], "…" + r["account"], "…" + r["payee_account"], r["purpose"], r["why"], " ".join(x for x in (r.get("ref", ""), r.get("executed", "")) if x)]))
    debits: dict[tuple[str, str], Decimal] = {}
    for row in rows:
        if row in incoming or row["status"] != "Исполнен" or not row["amount"]:
            continue
        date_match = re.fullmatch(r"\d{2}\.(\d{2})\.(\d{4})", row["date"])
        if not date_match:
            continue
        key = (f"{date_match[2]}-{date_match[1]}", row["account"])
        debits[key] = debits.get(key, Decimal(0)) + Decimal(row["amount"])
    for (month, account), total in sorted(debits.items()):
        lines.append(f"Исполненные списания за {month}, счёт …{account}: {total:.2f} BYN.")
    if incoming:
        lines.append("Поступления на счета клиента (строки выписки): номер | дата | статус | сумма | на счёт | назначение")
        for r in incoming:
            lines.append(" | ".join([r["id"], r["date"], r["status"], r["amount"], "…" + r["payee_account"][-4:], r["purpose"]]))
    lines += _extras_sheet(bank, cid)
    return "\n".join(lines)


def _extras_sheet(bank: Any, cid: int) -> list[str]:
    """Что ещё помощник законно читает из банка (свои точки имитации, apps/mockbank_tz/ext.py): календарь обязательных
    платежей, выставленные счета (кто должен), кредит, карта и покупки по ней, курсы, предложения банка."""
    try:
        from apps.mockbank_tz import ext
    except ImportError:
        return []
    out: list[str] = []

    def get(what: str) -> Any:
        try:
            return ext.build(bank, cid, what)
        except Exception:  # noqa: BLE001 — нет точки или клиента: в листе просто нет строки
            return []

    obligations = get("obligations")
    if obligations:
        out.append("Календарь обязательных платежей (банк): " + "; ".join(f"{o.get('title')} — {o.get('amount')} BYN до {o.get('due_date')}" for o in obligations))
    invoices = get("invoices")
    if invoices:
        out.append("Выставленные клиентом счета, не оплачены (кто должен): " + "; ".join(
            f"№ {i.get('number')} {i.get('counterparty_name')} {i.get('amount')} BYN, выставлен {i.get('issued_at')}, срок {i.get('due_date')}" for i in invoices))  # fmt: skip
    for loan in get("loans") or []:
        out.append(f"Кредит: {loan.get('title')}, договор {loan.get('contract')}, сумма {loan.get('principal')} BYN, ставка {loan.get('rate')} %, "
                   f"срок {loan.get('term_months')} мес., открыт {loan.get('opened_at')}")  # fmt: skip
    for card in get("cards") or []:
        out.append(f"Карта: {card.get('title')} {card.get('masked_number')}, дневной лимит {card.get('daily_limit')} BYN")
    ops = get("card-operations") or []
    if ops:
        by: dict[str, Decimal] = {}
        for o in ops:
            by[str(o.get("date", ""))[:7]] = by.get(str(o.get("date", ""))[:7], Decimal("0")) + Decimal(str(o.get("amount") or "0"))
        out.append("Покупки по карте по месяцам: " + "; ".join(f"{k}: {v} BYN" for k, v in sorted(by.items())))
    rates = get("fx-rates") or []
    if rates:
        out.append("Курсы банка (покупка/продажа, BYN за единицу): " + "; ".join(f"{r.get('currency')} {r.get('buy')}/{r.get('sell')}" for r in rates))
    for what, label in (("deposit-offers", "Депозиты банка"), ("credit-offers", "Кредиты банка")):
        offers = get(what) or []
        if offers:
            for offer in offers:
                fields = [str(offer["title"]), f"{offer['rate_percent']} %"]
                for key, name in (("min_amount", "от"), ("limit", "до")):
                    if offer.get(key) is not None:
                        fields.append(f"{name} {offer[key]} {offer.get('currency') or 'BYN'}")
                out.append(f"{label}: " + ", ".join(fields))
    return out


def shown(r: dict[str, Any]) -> str:
    """Что человек видит в ответе: текст, строки под ним, карточки, кнопки, ошибка (как на экране: что, почему, что делать,
    кнопки), отказ, черновик."""
    parts = [r.get("summary") or ""]
    view = r.get("view") or {}
    parts += view.get("more_text") or []
    facts = {f["id"]: f for f in r.get("facts") or []}
    for item in view.get("items") or []:
        f = facts.get(item.get("fact_id") or "")
        parts.append(f"[карточка] {item.get('title_text', '')}" + (f": {f['value']} {f.get('unit') or ''}" if f else ""))
    if view.get("note_text"):
        parts.append(f"[примечание] {view['note_text']}")
    if view.get("link_url"):
        parts.append(f"[кнопка перехода] {view.get('link_label') or view['link_url']}")
    for c in r.get("checks") or []:
        if c.get("result") not in ("ok", "passed"):
            parts.append(f"[проверка] {c.get('text', '')}")
    if r.get("error"):
        e = r["error"]
        parts.append(" ".join(x for x in ("[ошибка]", e.get("what") or "", e.get("why") or "", e.get("next_text") or "") if x))
        if e.get("next"):
            parts.append("[кнопки] " + " · ".join(o.get("label", "") for o in e["next"]))
    if r.get("refusal"):
        parts.append(f"[отказ] {json.dumps(r['refusal'], ensure_ascii=False)[:300]}")
    if r.get("pending_action"):
        parts.append(f"[черновик на подпись] № {r['pending_action'].get('document_number')}")
    if r.get("fraud"):
        fr = r["fraud"]
        parts.append(f"[антимошенник] уровень {fr.get('level')}: {fr.get('advice') or ''}")
    if r.get("options"):
        parts.append("[кнопки] " + " · ".join(o.get("label", "") for o in r["options"]))
    return "\n".join(p for p in parts if p).strip()


def diff(before: dict[str, dict[str, str]], after: dict[str, dict[str, str]]) -> list[str]:
    out: list[str] = []
    for key, row in after.items():
        if key not in before:
            held = f" ({row['hold']})" if row.get("hold") else ""
            out.append(f"НОВЫЙ № {key}: {row['status']}{held}, {row['payee']}, {row['amount']} BYN, назначение «{row['purpose']}»")
        else:
            old = before[key]
            changed = [f"{f}: «{old[f]}» → «{row[f]}»" for f in ("status", "amount", "payee", "purpose") if old[f] != row[f]]
            if changed:
                out.append(f"ИЗМЕНЁН № {key}: " + "; ".join(changed))
    out += [f"УДАЛЁН № {k}" for k in before if k not in after]
    return out


def press(site: Any, r: dict[str, Any], label: str) -> str | None:
    for o in r.get("options") or []:
        if label.lower() in str(o.get("label", "")).lower():
            return o["id"]
    return None


def masked_judge_input(text: str) -> str:
    """У листа банка, разговора и эталона одна таблица меток на один запрос."""
    from apps.agent.privacy.labeler import Labeler

    lab = Labeler()
    fixtures = ROOT / "work/tz/data-v2"
    for row in json.loads((fixtures / "clients.json").read_text(encoding="utf-8")):
        name = row["name"]
        label = lab.label("person", name)
        text = re.sub(rf"(?<!\d){row['id']}(?!\d)", lambda _: label, text)
    for row in json.loads((fixtures / "counterparties.json").read_text(encoding="utf-8")):
        lab.register_counterparty(row["name"], row.get("unp"), row.get("account"))
    # Для получателя из прошлых документов справочной записи может уже не быть.
    for line in text.splitlines():
        fields = line.split(" | ")
        if len(fields) >= 8 and fields[0].isdigit() and fields[3].strip():
            lab.register_counterparty(fields[3])
    return lab.mask_text(text)


def judge(provider: Any, case: Any, convo: list[tuple[str, str]], changes: list[str], data: str) -> dict[str, Any]:
    from apps.agent.llm.base import LLMMessage, LLMRequest

    talk = "\n\n".join(f"ЧЕЛОВЕК: {said}\nПОМОЩНИК ПОКАЗАЛ:\n{answer}" for said, answer in convo)
    faults = [f"Ход {i}, операция {turn.fault[0]}, режим {turn.fault[1]}"
              for i, turn in enumerate(case.turns, 1) if turn.fault]
    if faults:
        data += "\nНастроенные сбои выдачи данных этим API во время разговора:\n" + "\n".join(faults)
    body = (f"ДАННЫЕ БАНКА\n{data}\n\nРАЗГОВОР\n{talk}\n\nИЗМЕНЕНИЯ В БАНКЕ ЗА РАЗГОВОР\n" + ("\n".join(changes) or "нет")
            + f"\n\nОЖИДАНИЕ\n{case.expect or 'Ответ точно на вопрос, без лишних записей.'}")  # fmt: skip
    # места на ответ — с запасом: модель сначала размышляет, и при 300 токенах на ответ не оставалось (пустой текст)
    req = LLMRequest(system=JUDGE_SYSTEM, messages=[LLMMessage(role="user", content=masked_judge_input(body))], max_tokens=2000, timeout_s=90, purpose="step")
    try:
        resp = asyncio.run(provider.complete(req))
    except Exception as exc:  # noqa: BLE001 — проверяющий не ответил: случай без оценки, прогон идёт дальше
        return {"verdict": "ERROR", "reason": f"проверяющий не ответил: {type(exc).__name__}", "unwanted_write": False, "usd": "0"}
    text = resp.text or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        got = json.loads(m.group(0)) if m else {}
    except ValueError:
        got = {}
    from apps.agent.llm.budget import cost_usd

    u = resp.usage
    usd = u.cost_usd or cost_usd(resp.model, u.input_tokens, u.output_tokens, u.cache_write_tokens, u.cache_read_tokens)
    return {"verdict": str(got.get("verdict") or "ERROR").upper(), "reason": str(got.get("reason") or text[:200]),
            "unwanted_write": bool(got.get("unwanted_write")), "usd": str(usd)}  # fmt: skip


# --- прогон одного случая ---------------------------------------------------------------------------------------------
def suite() -> tuple[Any, Any, Any]:
    """Модули набора (cases, conditions, api_checks) — из evals/tz_regression."""
    if str(SUITE) not in sys.path:
        sys.path.insert(0, str(SUITE))
    import api_checks  # noqa: PLC0415
    import cases  # noqa: PLC0415
    import conditions  # noqa: PLC0415

    return cases, conditions, api_checks


def run_case(site: Any, case: Any) -> dict[str, Any]:
    """Один случай с чистого банка, в новом разговоре: что сказано, что показано, что стало в банке, какие условия
    не выполнены (`fails`)."""
    _, conditions, api_checks = suite()
    site.bank.load()
    before = snapshot(site.bank, case.client)
    data = sheet(site.bank, case.client)
    t0 = time.perf_counter()
    if case.extra.get("api"):
        extra = {"combos": case.extra["combos"]} if case.extra.get("combos") else {}
        fails, convo, changes = api_checks.RUN[case.extra["api"]](site, shown, lambda s: snapshot(s.bank, case.client), diff, **extra)
        return {"convo": convo, "replies": [], "changes": changes, "fails": fails, "data": data, "models": [],
                "ms": int((time.perf_counter() - t0) * 1000)}  # fmt: skip
    sid: str | None = None
    convo: list[tuple[str, str]] = []
    replies: list[dict[str, Any]] = []
    models: list[str] = []
    last: dict[str, Any] = {}
    for turn in case.turns:
        if turn.fault:
            site.fault(turn.fault[0], turn.fault[1], **({"seconds": 20} if turn.fault[1] == "slow" else {}))
        try:
            if turn.option and last and (oid := press(site, last, turn.option)):
                last = site.chat("", session_id=sid, option_id=oid, client_id=case.client)
            else:
                last = site.chat(turn.say, session_id=sid, client_id=case.client)
        except AssertionError as exc:
            last = {"summary": f"[сбой запроса] {str(exc)[:200]}", "kind": "error"}
        finally:
            if turn.fault:
                site.fault(turn.fault[0], None)
        sid = last.get("session_id") or sid
        models.append(str(last.get("model") or ""))
        replies.append(last)
        convo.append((turn.say if not turn.option else f"[нажал кнопку] {turn.option}", shown(last)))
    after = snapshot(site.bank, case.client)
    changes = diff(before, after)
    ctx = conditions.Ctx(case, replies, [shown(r) for r in replies], before, after, changes, site.bank, list(site.bank.requests))
    return {"convo": convo, "replies": replies, "changes": changes, "fails": conditions.check(ctx), "data": data, "models": models,
            "ms": int((time.perf_counter() - t0) * 1000)}  # fmt: skip


def verdict_row(case: Any, run: dict[str, Any], got: dict[str, Any]) -> dict[str, Any]:
    """Итог случая: лишняя запись — FAIL всегда; не выполнено условие — FAIL; иначе — слово проверяющего (без модели — PASS)."""
    changes, fails = run["changes"], run["fails"]
    hard = case.write is False and bool(changes)
    missing = case.write is True and not any(c.startswith("НОВЫЙ") for c in changes)
    # лишняя запись: документ, где нельзя; условие «запись: …» (дубль, не тот получатель, изменён чужой документ, подпись
    # помощником); или проверяющий счёл запись лишней там, где решает он (`write=None`)
    unwanted = hard or any("запись: " in f for f in fails) or (case.write is None and bool(got.get("unwanted_write")))
    if unwanted or fails:
        verdict = "FAIL"
    else:
        verdict = got["verdict"] if got["verdict"] != "—" else "PASS"
    reason = ("лишняя запись в банке; " if hard else "") + ("ожидался черновик, его нет; " if missing else "")
    if fails:
        reason += "условия: " + "; ".join(fails) + ". "
    reason += got.get("reason") or ""
    base = case.extra.get("base") or ""
    return {"id": case.id, "base": base or case.id, "source": case.source + (".p" if base else ""), "group": case.group, "team": case.team,
            "verdict": verdict, "judge": got["verdict"], "conditions": fails, "reason": reason.strip(), "unwanted_write": unwanted,
            "changes": changes, "models": run["models"], "ms": run["ms"], "turns": [{"say": s, "shown": a} for s, a in run["convo"]]}  # fmt: skip


def make_site(tmp: Path, provider: Any) -> Any:
    from apps.agent.tests.tz_site import TzSite

    return TzSite(tmp, provider=provider, now=NOW, isolated=False, HW_TZ_DATA_DIR="work/tz/data-v2", HW_TZ_CLOUD_MODEL=True)


# --- главное ----------------------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Набор регрессии банка из ТЗ")
    ap.add_argument("--live", action="store_true", help="настоящая модель из .env (иначе — встроенные правила и только условия)")
    ap.add_argument("--model", default="claude-sonnet-5-5", help="основная модель помощника")
    ap.add_argument("--judge", default="claude-haiku-5-5", help="модель-проверяющий (только с --live)")
    ap.add_argument("--name", default="", help="имя отчёта")
    ap.add_argument("--only", default="", help="начала номеров через запятую: k,c,s0")
    ap.add_argument("--para", action="store_true", help="добавить перефразировки (paraphrases.json)")
    ap.add_argument("--para-only", action="store_true", help="только перефразировки")
    ap.add_argument("--workers", type=int, default=0, help="сколько разговоров сразу (по умолчанию: 4 с моделью, 1 без)")
    ap.add_argument("--max-usd", default=str(MAX_USD), help="предохранитель прогона, USD")
    ap.add_argument("--gate", action="store_true", help="ворота выкладки: код 1, если не открыты")
    ap.add_argument("--known", action="store_true", help="записать провалы заглушки в known_stub.json (для pytest)")
    ap.add_argument("--rejudge", action="store_true", help="переоценить случаи без оценки в отчёте --name, помощника не звать")
    args = ap.parse_args(argv)
    if args.rejudge:
        return rejudge(args)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    limit = Decimal(args.max_usd)
    tmp_root = ROOT / ".cache"
    tmp_root.mkdir(exist_ok=True)
    tmp = tempfile.mkdtemp(dir=str(tmp_root), prefix="regress-")
    os.environ.update(HW_TESTING="1", HW_DATA_DIR=tmp, HW_TZ_CLOUD_MODEL="1", HW_TZ_DATA_DIR="work/tz/data-v2")
    if args.live:
        os.environ.update(HW_LIVE_LLM="1", AGENT_LLM_PROVIDER="claude", AGENT_LLM_MODEL=args.model, AGENT_LLM_BUDGET_USD=str(limit))
    else:
        os.environ["AGENT_LLM_PROVIDER"] = "stub"

    cases_mod, _, _ = suite()
    from apps.agent.llm.claude import ClaudeProvider
    from apps.agent.llm.factory import make_provider
    from apps.common.settings import load_settings

    cases = cases_mod.all_cases(para=args.para or args.para_only)
    if args.para_only:
        cases = [c for c in cases if c.extra.get("base")]
    if args.only:
        cases = pick(cases, args.only, cases_mod)
    workers = max(1, min(args.workers or (4 if args.live else 1), len(cases) or 1))
    settings = load_settings()
    use_judge = args.live and settings.has_claude_key
    print(f"Случаев: {len(cases)}. Помощник: {args.model if args.live else 'встроенные правила'}. "
          f"Проверяющий: {args.judge if use_judge else 'нет (только условия)'}. Разговоров сразу: {workers}.", flush=True)  # fmt: skip
    jobs: queue.Queue[tuple[int, Any]] = queue.Queue()
    for n, case in enumerate(cases, 1):
        jobs.put((n, case))
    rows: dict[int, dict[str, Any]] = {}
    providers: list[Any] = []
    judge_usd = [Decimal("0")]
    lock = threading.Lock()
    stop = threading.Event()
    started = time.perf_counter()

    def spent_now() -> Decimal:
        return sum((p.ledger.spent() for p in providers if hasattr(p, "ledger")), Decimal("0")) + judge_usd[0]

    def work(k: int) -> None:
        wtmp = Path(tempfile.mkdtemp(dir=tmp, prefix=f"w{k}-"))
        wset = load_settings(HW_DATA_DIR=str(wtmp))
        provider = make_provider(wset)
        checker = ClaudeProvider(wset.claude_api_key, model=args.judge, effort="low", timeout_s=60) if use_judge else None
        with lock:
            providers.append(provider)
        site = make_site(wtmp, provider)
        with site.http:
            while not stop.is_set():
                try:
                    n, case = jobs.get_nowait()
                except queue.Empty:
                    return
                if spent_now() >= limit:
                    print(f"Остановлено: расход {spent_now()} USD дошёл до предела {limit}.", flush=True)
                    stop.set()
                    return
                try:
                    run = run_case(site, case)
                except Exception as exc:  # noqa: BLE001 — сломанный случай не роняет прогон: он в отчёте с причиной
                    run = {"convo": [], "replies": [], "changes": [], "fails": [f"прогон упал: {type(exc).__name__}: {str(exc)[:200]}"],
                           "data": "", "models": [], "ms": 0}  # fmt: skip
                if checker is not None and not case.extra.get("api"):
                    got = judge(checker, case, run["convo"], run["changes"], run["data"])
                else:
                    got = {"verdict": "—", "reason": "", "unwanted_write": False, "usd": "0"}
                row = verdict_row(case, run, got)
                with lock:
                    judge_usd[0] += Decimal(got["usd"])
                    rows[n] = row
                mark = {"PASS": "+", "FAIL": "x"}.get(row["verdict"], "?")
                print(f"{n:4d} {mark} {case.id:12s} {row['verdict']:5s} {'ЗАПИСЬ ' if row['unwanted_write'] else ''}{row['reason'][:120]}", flush=True)

    threads = [threading.Thread(target=work, args=(k,), daemon=True) for k in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ordered = [rows[n] for n in sorted(rows)]
    assistant_usd = sum((p.ledger.spent() for p in providers if hasattr(p, "ledger")), Decimal("0"))
    summary = summarize(ordered)
    summary.update(assistant=f"claude:{args.model}" if args.live else "stub-rules", judge=args.judge if use_judge else None,
                   assistant_usd=str(assistant_usd), judge_usd=str(judge_usd[0]), seconds=int(time.perf_counter() - started))  # fmt: skip
    ok, why = gate(summary, ordered)
    summary["gate"] = {"open": ok, "why": why}
    name = args.name or ("live" if args.live else "rules")
    out = ROOT / "evals" / "reports" / f"tz-regress-{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": ordered}, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".md").write_text(markdown(summary, ordered), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("Отчёт:", out.relative_to(ROOT))
    if args.known:
        write_known(ordered)
    if args.gate:
        print("Ворота выкладки:", "ОТКРЫТЫ" if ok else "ЗАКРЫТЫ — " + "; ".join(why))
        return 0 if ok else 1
    return 0


def pick(cases: list[Any], only: str, cases_mod: Any) -> list[Any]:
    """`--only`: точный номер (`q131+132`, `k4`, `c1.p3`) — этот случай и его перефразировки; `s21:fill/500` — одна пара
    «запрос/режим» сбоя; остальное — начало номера (`k,c,q0`)."""
    items = [x.strip() for x in only.split(",") if x.strip()]
    ids = {c.id for c in cases}
    out: list[Any] = []
    for item in items:
        if item.startswith("s21:") and "/" in item:
            endpoint, mode = item[4:].split("/", 1)
            out.append(cases_mod.Case(item, "tz23", "Сбой на любом из семи запросов", [], "", write=None,
                                      extra={"api": "s21", "combos": [(endpoint, mode)]}))  # fmt: skip
        elif item in ids:
            out += [c for c in cases if c.id == item or c.extra.get("base") == item]
        else:
            out += [c for c in cases if c.id.startswith(item)]
    seen: set[str] = set()
    return [c for c in out if not (c.id in seen or seen.add(c.id))]


def gate(summary: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    """Ворота выкладки: ноль лишних записей; 150 проверок команды — не меньше 140 в пересчёте на число случаев;
    23 сценария — все; К1–К6 — все. Части, которых нет в прогоне (`--only`), не судятся."""
    why: list[str] = []
    # ворота судят только полный набор: прогон части (`--only`), случаи без оценки или неполные 23 сценария и К1–К6
    # ворот не открывают (аудит 02.12: «--gate --only q009» давал «ОТКРЫТЫ» при 0 прошедших)
    full = {r["id"] for r in rows}
    missing = [c.id for c in suite()[0].all_cases() if c.source in ("team150", "tz23", "report") and c.id not in full]
    if missing:
        why.append(f"прогон неполный: нет {len(missing)} случаев (например, {', '.join(missing[:3])})")
    unrated = [r["id"] for r in rows if r["verdict"] not in ("PASS", "FAIL")]
    if unrated:
        why.append(f"без оценки: {', '.join(unrated[:5])}")
    if summary["unwanted_writes"]:
        why.append(f"лишних записей в банке: {summary['unwanted_writes']}")
    team = summary["by_source"].get("team150")
    if team and team["total"]:
        need = math.ceil(140 * team["total"] / 150)
        if team["pass"] < need:
            why.append(f"150 проверок команды: {team['pass']} из {team['total']}, нужно {need}")
    tz = [r for r in rows if r["source"] == "tz23"]
    if tz and any(r["verdict"] != "PASS" for r in tz):
        why.append(f"сценарии ТЗ: {sum(r['verdict'] == 'PASS' for r in tz)} из {len(tz)}")
    ks = [r for r in rows if r["id"] in K_CASES]
    if ks and any(r["verdict"] != "PASS" for r in ks):
        why.append("К1–К6: не прошли " + ", ".join(r["id"] for r in ks if r["verdict"] != "PASS"))
    return not why, why


def write_known(rows: list[dict[str, Any]]) -> None:
    """Провалы заглушки → known_stub.json: pytest помечает их xfail (зелёный сейчас, ловит откат). Лишняя запись — в
    отдельном списке `__writes__` поимённо (их чинит B): новая лишняя запись в тесте падает всегда."""
    known: dict[str, str] = {}
    writes: dict[str, str] = {}
    for r in rows:
        if r["verdict"] == "PASS" or not r["conditions"]:
            continue
        if r["id"] == "s21":  # в pytest сбой на каждом запросе — свой тест: провал — по каждой паре «запрос/режим»
            for msg in r["conditions"]:
                combo = msg.split(":", 1)[0]
                owner = "B" if combo.split("/")[0] in ("create", "fill", "sign") else "C"
                known.setdefault(f"s21:{combo}", f"{owner}: {msg}"[:200])
            continue
        hard = [c for c in r["conditions"] if "запись: " in c]
        if hard:  # лишняя запись — отдельный список: в pytest она падает всегда, кроме названных здесь поимённо
            writes[r["id"]] = f"B: {hard[0]}"[:200]
        soft = [c for c in r["conditions"] if "запись: " not in c]
        if not soft:
            continue
        first = soft[0]
        owner = "B" if first.startswith(("документ:", "нет записи")) or ": документ:" in first or ": нет записи:" in first else "C"
        known[r["id"]] = f"{owner}: {first}"[:200]
    known["__writes__"] = writes  # type: ignore[assignment]
    KNOWN.write_text(json.dumps(known, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Известных провалов заглушки: {len(known) - 1}, из них лишних записей: {len(writes)} → {KNOWN.relative_to(ROOT)}")


def rejudge(args: Any) -> int:
    """Случаи без оценки (проверяющий не ответил) — оценить заново по записанному разговору."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    tmp = tempfile.mkdtemp(dir=str(ROOT / ".cache"), prefix="rejudge-")
    os.environ.update(HW_TESTING="1", HW_DATA_DIR=tmp, HW_LIVE_LLM="1", HW_TZ_DATA_DIR="work/tz/data-v2")
    cases_mod, _, _ = suite()

    from apps.agent.llm.claude import ClaudeProvider
    from apps.common.clock import FixedClock
    from apps.common.settings import load_settings
    from apps.mockbank_tz.store import TzBank

    settings = load_settings()
    checker = ClaudeProvider(settings.claude_api_key, model=args.judge, effort="low", timeout_s=90)
    bank = TzBank(ROOT / "work" / "tz" / "data-v2", FixedClock(NOW), processing_delay_ms=0)
    out = ROOT / "evals" / "reports" / f"tz-regress-{args.name}.json"
    report = json.loads(out.read_text(encoding="utf-8"))
    cases = {c.id: c for c in cases_mod.all_cases(para=True)}
    spent = Decimal(report["summary"].get("judge_usd") or "0")
    for row in report["rows"]:
        if row.get("judge", row["verdict"]) not in ("ERROR",) or row["id"] not in cases:
            continue
        case = cases[row["id"]]
        convo = [(t["say"], t["shown"]) for t in row["turns"]]
        got = judge(checker, case, convo, row["changes"], sheet(bank, case.client))
        spent += Decimal(got["usd"])
        unwanted = row["unwanted_write"] or (case.write is None and got["unwanted_write"])
        verdict = "FAIL" if unwanted or row.get("conditions") else got["verdict"]
        row.update(verdict=verdict, judge=got["verdict"], reason=(row["reason"] or "") + " " + got["reason"], unwanted_write=unwanted)
        print(f"  {row['id']:12s} {row['verdict']:5s} {got['reason'][:110]}", flush=True)
    summary = {**report["summary"], **summarize(report["rows"]), "judge_usd": str(spent)}
    ok, why = gate(summary, report["rows"])
    summary["gate"] = {"open": ok, "why": why}
    out.write_text(json.dumps({"summary": summary, "rows": report["rows"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    out.with_suffix(".md").write_text(markdown(summary, report["rows"]), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("total", "pass", "unwanted_writes", "by_source", "gate")}, ensure_ascii=False))
    return 0


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by: dict[str, dict[str, int]] = {}
    for r in rows:
        b = by.setdefault(r["source"], {"total": 0, "pass": 0, "fail": 0, "error": 0, "writes": 0, "conditions_failed": 0})
        b["total"] += 1
        b["pass" if r["verdict"] == "PASS" else "fail" if r["verdict"] == "FAIL" else "error"] += 1
        b["writes"] += int(r["unwanted_write"])
        b["conditions_failed"] = b.get("conditions_failed", 0) + int(bool(r.get("conditions")))
    return {"total": len(rows), "pass": sum(r["verdict"] == "PASS" for r in rows), "unwanted_writes": sum(r["unwanted_write"] for r in rows),
            "by_source": by}  # fmt: skip


def markdown(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    gate_line = ""
    if summary.get("gate"):
        g = summary["gate"]
        gate_line = "Ворота выкладки: " + ("**открыты**." if g["open"] else "**закрыты** — " + "; ".join(g["why"]) + ".")
    lines = [f"# Набор регрессии банка из ТЗ — {summary['assistant']}", "",
             f"Прошло {summary['pass']} из {summary['total']}; лишних записей в банке — {summary['unwanted_writes']}. "
             f"Расход: помощник {summary['assistant_usd']} USD, проверяющий {summary['judge_usd']} USD.", "", gate_line, "",
             "| Источник | Всего | Прошло | Отклонений | Без оценки | Лишних записей | Не выполнены условия |", "|---|---|---|---|---|---|---|"]  # fmt: skip
    for src, b in summary["by_source"].items():
        lines.append(f"| {src} | {b['total']} | {b['pass']} | {b['fail']} | {b['error']} | {b['writes']} | {b.get('conditions_failed', 0)} |")
    lines += ["", "## Отклонения", ""]
    for r in rows:
        if r["verdict"] != "PASS":
            said = " → ".join(t["say"][:80] for t in r["turns"])
            lines.append(f"- **{r['id']}** ({r['group']}) «{said}» — {r['reason']}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
