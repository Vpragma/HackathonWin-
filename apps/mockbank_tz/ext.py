"""Своё дополнение к API банка из ТЗ: продукты, которых в описании организаторов нет (запись человека 02.12 12:10, п. 5).

Помощник в «Веже» умеет больше, чем семь операций ТЗ: как сэкономить, какая карта с возвратом выгоднее, кредит и
досрочное погашение, депозиты, карты, курсы, пакеты услуг, кто должен, календарь обязательных платежей. Чтобы то же
работало в банке из ТЗ, у имитации есть свои точки `GET /api/v1/clients/{id}/ext/{что}`. Точки организаторов и их ответы
не меняются; данные организаторов (`work/tz/data*`) — тоже: всё здесь строится от сегодняшней даты и карточки клиента.

Числа отчётов (экономия, возврат по картам, график кредита) считает общий код проекта в переходнике
(`apps/common/money_reports.py`) — по этим данным и по выписке банка, как уже считаются траты по категориям.
Все организации, счета, карты и УНП вымышлены.
"""

# ruff: noqa: E501  — таблицы данных

from __future__ import annotations

import calendar
import hashlib
from datetime import date, timedelta
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from apps.mockbank_tz.store import ApiError, TzBank

WHAT = ("categories", "card-operations", "cards", "loans", "card-products", "tariff-plans", "deposit-offers", "deposits",
        "credit-offers", "fx-rates", "tariffs", "invoices", "obligations")  # fmt: skip

# Покупки по бизнес-карте за месяц: (день, сумма, продавец, MCC). Сумма слегка гуляет от месяца к месяцу.
CARD_MONTH = [
    (2, "86.40", "АЗС «Белтопливо»", "5541"),
    (4, "54.20", "Гипермаркет «Простор»", "5411"),
    (7, "23.80", "Кофейня «Зерно»", "5814"),
    (9, "112.60", "АЗС «Белтопливо»", "5541"),
    (12, "39.00", "Мобильная связь «Сотка»", "4814"),
    (14, "47.30", "Столовая «Обед»", "5812"),
    (17, "16.90", "Такси «Городское»", "4121"),
    (20, "94.10", "АЗС «Белтопливо»", "5541"),
    (23, "61.70", "Канцтовары «Скрепка»", "5943"),
    (26, "29.40", "Кофейня «Зерно»", "5814"),
]
TRIPS = {3: ("398.00", "Авиакасса «Крыло»", "4511"), 6: ("264.00", "Гостиница «Неман»", "7011")}

CARD_PRODUCTS = [
    {"id": "cardp_road", "title": "Бизнес-карта «Дорога»", "rates": {"fuel": "5", "transport": "3"}, "base_rate": "0.5",
     "monthly_cap": "60.00", "monthly_fee": "9.00", "note": "Топливо и транспорт"},
    {"id": "cardp_lunch", "title": "Бизнес-карта «Обед»", "rates": {"cafe": "5", "groceries": "2"}, "base_rate": "0.5",
     "monthly_cap": "50.00", "monthly_fee": "6.00", "note": "Кафе и продукты"},
    {"id": "cardp_all", "title": "Бизнес-карта «Всё включено»", "rates": {}, "base_rate": "1", "monthly_cap": "80.00",
     "monthly_fee": "15.00", "note": "Один процент на все покупки"},
    {"id": "cardp_trip", "title": "Бизнес-карта «Поездки»", "rates": {"travel": "6", "fuel": "2"}, "base_rate": "0.5",
     "monthly_cap": "100.00", "monthly_fee": "12.00", "min_turnover": "500.00", "note": "Возврат при обороте от 500,00 BYN в месяц"},
]  # fmt: skip
TARIFF_PLANS = [
    {"id": "plan_start", "title": "Старт", "monthly_fee": "0.00", "payment_fee": "2.90", "free_payments": 0, "cash_percent": "2.5"},
    {"id": "plan_light", "title": "Лёгкий", "monthly_fee": "15.00", "payment_fee": "1.20", "free_payments": 10, "cash_percent": "1.5"},
    {"id": "plan_business", "title": "Бизнес", "monthly_fee": "45.00", "payment_fee": "0.00", "free_payments": 0, "cash_percent": "1.0"},
]  # fmt: skip
DEPOSIT_OFFERS = [
    {"id": "dep_flex", "title": "Депозит «Гибкий»", "currency": "BYN", "rate_percent": "9.5", "term_days": 95, "min_amount": "1000.00", "early_withdrawal": True},
    {"id": "dep_term", "title": "Депозит «Срочный»", "currency": "BYN", "rate_percent": "12.0", "term_days": 370, "min_amount": "5000.00", "early_withdrawal": False},
    {"id": "dep_usd", "title": "Депозит «Валютный»", "currency": "USD", "rate_percent": "2.0", "term_days": 370, "min_amount": "500.00", "early_withdrawal": False},
]  # fmt: skip
CREDIT_OFFERS = [
    {"id": "co_overdraft", "kind": "overdraft", "title": "Овердрафт к расчётному счёту", "limit": "5000.00", "currency": "BYN",
     "rate_percent": "18.0", "term_months": 12, "conditions": "Лимит — по оборотам за три месяца; погашение поступлениями на счёт."},
    # три учебных кредита: чем больше сумма от, тем ниже ставка
    {"id": "co_working", "kind": "credit", "title": "Кредит «Старт»", "min_amount": "1000.00", "limit": "15000.00",
     "currency": "BYN", "rate_percent": "19.5", "term_months": 12, "conditions": "Без залога; решение за один день."},
    {"id": "co_growth", "kind": "credit", "title": "Кредит «Оборот»", "min_amount": "15000.00", "limit": "60000.00",
     "currency": "BYN", "rate_percent": "15.0", "term_months": 36, "conditions": "Без залога; досрочно — без комиссии."},
    {"id": "co_invest", "kind": "credit", "title": "Кредит «Развитие»", "min_amount": "60000.00", "limit": "250000.00",
     "currency": "BYN", "rate_percent": "11.5", "term_months": 60, "conditions": "Под залог оборудования или поручительство."},
]  # fmt: skip
FX = [("USD", "3.2150", "3.2650"), ("EUR", "3.4800", "3.5450"), ("RUB", "0.0396", "0.0412")]  # BYN за единицу валюты
TARIFFS = [
    {"code": "pay_inside", "title": "Платёж внутри банка", "fixed": "0.00"},
    {"code": "pay_other", "title": "Платёж в другой банк", "fixed": "1.20"},
    {"code": "pay_urgent", "title": "Срочный платёж", "fixed": "3.00"},
    {"code": "cash_out", "title": "Снятие наличных с бизнес-карты", "percent": "1.5", "min_fee": "2.00"},
    {"code": "certificate", "title": "Справка об остатке или о наличии счёта", "fixed": "5.00"},
]  # fmt: skip


def _add_months(day: date, n: int) -> date:
    month = day.month - 1 + n
    year, month = day.year + month // 12, month % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def _seed(cid: int) -> int:
    return int(hashlib.sha256(str(cid).encode()).hexdigest()[:6], 16)


def _directory_of(bank: TzBank, cid: int) -> list[dict[str, Any]]:
    ids = set(bank.links.get(cid, []))
    seen: dict[str, dict[str, Any]] = {}
    for r in bank.directory:
        if str(r.get("counterparty_id")) in ids:
            seen.setdefault(str(r.get("unp") or r.get("name")), r)  # у одного получателя бывает два счёта
    return list(seen.values())


# Категории документов (запись человека 02.12 13:55, п. 1): у API организаторов их нет — размечает своё дополнение по
# получателю и назначению. Ключи — те же, что у «Вежи» (apps/web/src/format/category.ts): экран и помощник читают одно.
CATEGORY_RULES: tuple[tuple[str, str, str], ...] = (
    ("taxes", "tax", r"имнс|налог"),
    ("taxes", "fszn", r"фсзн|взнос"),
    ("rent", "rent", r"аренд"),
    ("salary", "salary", r"зарплат|заработн"),
    ("ads", "ads", r"реклам"),
    ("telecom", "telecom", r"связ[ьи]|интернет|телефон"),
    ("transport", "transport", r"доставк|перевозк|транспорт|топлив"),
    ("fees", "fee", r"комисси"),
    ("suppliers", "supplier", r"оборудован|товар|материал|упаковк|картон|расходник|сыр[ьб]|поставк|монтаж|ремонт|услуг|консультац|работ"),
)


def category_of(payee: str, purpose: str) -> tuple[str, str]:
    """Категория платежа и правило, по которому она поставлена: «rule:rent». Ничего не подошло — «other»."""
    import re as _re

    low = f"{payee} {purpose}".lower().replace("ё", "е")
    for key, rule, rx in CATEGORY_RULES:
        if _re.search(rx, low):
            return key, f"rule:{rule}"
    return "other", "rule:other"


def _attr(doc: dict[str, Any], name: str) -> str:
    return next((str(a.get("value") or "") for a in doc.get("attributes") or [] if a.get("enumName") == name), "")


def _card_blocked(done: list[dict[str, Any]], card_id: str) -> bool:
    """Последнее подписанное действие с картой: блокировка — заблокирована, разблокировка — снова действует."""
    acts = [d["details"].get("action") for d in done if d["type"] == "card_action" and d["details"].get("card_id") == card_id]
    return bool(acts) and acts[-1] == "block"


def build(bank: TzBank, cid: int, what: str) -> Any:
    """Данные одной точки для клиента. Карточки и кредита у клиента без счетов нет; каталоги банка — у всех."""
    client = bank.client(cid)
    today = bank.now().date()
    accounts = [str(a) for a in client.get("accounts") or []]
    main = accounts[0] if accounts else ""
    holder = str((client.get("contacts") or {}).get("chiefName") or client.get("name") or "")
    tail = f"{_seed(cid) % 9000 + 1000}"
    if what == "card-products":
        return CARD_PRODUCTS
    if what == "categories":
        # поступление — документ, где получатель — счёт клиента (так в своём наборе данных); остальное — по правилам
        out = []
        for doc in bank.documents.get(cid, []):
            if _attr(doc, "COMMON_COLUMNS_CONTRAGENT_ACCOUNT") in accounts:
                key, why = "income", "rule:incoming"
            else:
                key, why = category_of(_attr(doc, "COMMON_COLUMNS_CONTRAGENT"), _attr(doc, "PAYMENT_PURPOSE"))
            out.append({"document_id": str(doc.get("id")), "category": key, "reason": why})
        return out
    done = [d for d in state(bank)["docs"].values() if d["client_id"] == cid and d["status"] == "ACCEPTED"]
    if what == "tariff-plans":
        changed = [d["details"].get("plan_id") for d in done if d["type"] == "request" and d["details"].get("kind") == "tariff_change"]
        return {"current": changed[-1] if changed else "plan_start", "plans": TARIFF_PLANS}
    if what == "deposit-offers":
        return DEPOSIT_OFFERS
    if what == "credit-offers":
        return CREDIT_OFFERS if accounts else []
    if what == "fx-rates":
        stamp = bank.now().replace(hour=9, minute=0, second=0, microsecond=0).isoformat()
        return [{"currency": c, "buy": b, "sell": s, "as_of": stamp} for c, b, s in FX]
    if what == "tariffs":
        return [{"currency": "BYN", "percent": None, "min_fee": None, "max_fee": None, "fixed": None, **t} for t in TARIFFS]
    if what == "deposits":
        # подписанное заявление на депозит — открытый депозит (сумма и счёт — из заявления)
        out = []
        for d in done:
            if d["type"] != "deposit_order":
                continue
            offer = next((o for o in DEPOSIT_OFFERS if o["id"] == d["details"].get("offer_id")), DEPOSIT_OFFERS[0])
            opened = date.fromisoformat(d["updated_at"][:10])
            out.append({"id": f"dep_{d['id']}", "account_iban": d.get("from_iban") or "", "offer_id": offer["id"], "title": offer["title"],
                        "amount": d.get("amount") or "0.00", "currency": offer["currency"], "rate_percent": offer["rate_percent"],
                        "opened_at": opened.isoformat(), "matures_at": (opened + timedelta(days=offer["term_days"])).isoformat(),
                        "status": "active"})  # fmt: skip
        return out
    if not main:
        return []
    if what == "cards":
        return [{"id": f"card_{cid}_1", "account_iban": main, "title": "Бизнес-карта предпринимателя", "masked_number": f"**** {tail}",
                 "holder": holder, "status": "blocked" if _card_blocked(done, f"card_{cid}_1") else "active",
                 "expires": f"{today.year + 2}-09", "daily_limit": "3000.00",
                 "daily_used": "0.00", "currency": "BYN"}]  # fmt: skip
    if what == "card-operations":
        rows: list[dict[str, Any]] = []
        month = _add_months(today.replace(day=1), -7)
        n = 0
        while month <= today:
            n += 1
            for i, (day, amount, name, mcc) in enumerate(CARD_MONTH):
                when = month.replace(day=day)
                if when > today:
                    continue
                cents = int(round(float(amount) * 100)) + (n % 4) * 270
                rows.append({"id": f"cop_{cid}_{n}_{i}", "account_iban": main, "date": when.isoformat(), "amount": f"{cents / 100:.2f}",
                             "merchant": name, "mcc": mcc, "card": f"**** {tail}"})  # fmt: skip
            if n in TRIPS and month.replace(day=10) <= today:
                amount, name, mcc = TRIPS[n]
                rows.append({"id": f"cop_{cid}_trip_{n}", "account_iban": main, "date": month.replace(day=10).isoformat(),
                             "amount": amount, "merchant": name, "mcc": mcc, "card": f"**** {tail}"})  # fmt: skip
            month = _add_months(month, 1)
        return rows
    if what == "loans":
        opened = _add_months(today.replace(day=10), -14)
        return [{"id": f"loan_{cid}_1", "title": "Кредит на пополнение оборотных средств", "contract": f"КР-{_seed(cid) % 400 + 100}/25",
                 "account_iban": main, "principal": "18000.00", "rate": "15.5", "term_months": 24, "opened_at": opened.isoformat(),
                 "first_due": _add_months(opened.replace(day=15), 1).isoformat(), "min_early": "500.00"}]  # fmt: skip
    if what == "invoices":
        # выставленные клиентом счета, ещё не оплаченные: «кто мне должен»
        buyers = [r for r in _directory_of(bank, cid) if str(r.get("name", "")).startswith("ООО")][-2:]
        out = []
        for k, r in enumerate(buyers, start=1):
            issued = today - timedelta(days=4 + 19 * (k - 1))  # один счёт ещё в сроке, второй просрочен
            out.append({"id": f"inv_{cid}_{k}", "direction": "outgoing", "number": f"С-{today:%m}{k:02d}", "issued_at": issued.isoformat(),
                        "due_date": (issued + timedelta(days=10)).isoformat(), "counterparty_unp": str(r.get("unp") or ""),
                        "counterparty_name": str(r.get("name") or ""), "amount": f"{1840 + 715 * k}.00", "currency": "BYN",
                        "description": f"Оказанные услуги по договору № {30 + k}", "status": "unpaid",
                        "paid_amount": "0.00"})  # fmt: skip
        return out
    if what == "obligations":
        year, month = today.year, today.month
        last = calendar.monthrange(year, month)[1]
        fszn = next((r for r in bank.directory if "ФСЗН" in str(r.get("name", ""))), {})
        imns = next((r for r in bank.directory if "ИМНС" in str(r.get("name", ""))), {})
        return [
            {"id": f"obl_{cid}_fszn_{month}", "kind": "fszn", "title": "Обязательные страховые взносы в ФСЗН", "amount": "243.60",
             "currency": "BYN", "due_date": date(year, month, min(15, last)).isoformat(), "recipient_unp": str(fszn.get("unp") or ""),
             "status": "upcoming"},
            {"id": f"obl_{cid}_tax_{month}", "kind": "tax", "title": "Единый налог для ИП", "amount": "215.00", "currency": "BYN",
             "due_date": date(year, month, min(22, last)).isoformat(), "recipient_unp": str(imns.get("unp") or ""), "status": "upcoming"},
        ]  # fmt: skip
    raise ApiError(404, f"Нет такого раздела: {what}")


# --- заявки: депозит, досрочное погашение, справка, карта, валюта, пакет услуг, напоминание --------------------------
# Это не платёжные поручения организаторов: свои документы со своими номерами («З-…»), их нет в списке документов ТЗ.
# Подписывает только человек — тем же одноразовым кодом на «учебный телефон», что и платёж.
DOC_TYPES = ("deposit_order", "loan_repayment", "request", "card_action", "fx_order", "assistant_reminder", "assistant_rule",
             "own_transfer", "payment_schedule")  # fmt: skip
TITLES = {"deposit_order": "Заявление на депозит", "loan_repayment": "Досрочное погашение кредита", "request": "Заявка",
          "card_action": "Действие с картой", "fx_order": "Поручение на обмен валюты", "assistant_reminder": "Напоминание",
          "assistant_rule": "Правило для помощника", "own_transfer": "Перевод между своими счетами",
          "payment_schedule": "Регулярный платёж"}  # fmt: skip
OTP_ATTEMPTS = 3


def state(bank: TzBank) -> dict[str, Any]:
    """Заявки этой копии банка. Сброс данных (`TzBank.load`) их стирает."""
    return bank.__dict__.setdefault("ext_state", {"docs": {}, "seq": 0, "keys": {}, "codes": {}})


def _digest(doc: dict[str, Any]) -> str:
    import json

    body = {k: doc.get(k) for k in ("type", "details", "amount", "currency", "from_iban", "to_iban", "purpose")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def create_doc(bank: TzBank, cid: int, body: dict[str, Any], key: str) -> dict[str, Any]:
    import json

    st = state(bank)
    same = json.dumps(body, sort_keys=True, ensure_ascii=False)
    if (cid, key) in st["keys"]:
        known_body, doc_id = st["keys"][(cid, key)]
        if known_body != same:
            raise ApiError(409, "Конфликт X-Idempotency-Key: ключ уже использован для другого запроса")
        return st["docs"][doc_id]
    kind = body.get("type")
    if kind not in DOC_TYPES:
        raise ApiError(400, f"Неизвестный вид заявки: {kind}")
    accounts = [str(a) for a in bank.client(cid).get("accounts") or []]
    for field in ("from_iban", "to_iban"):
        if body.get(field) and body[field] not in accounts:
            raise ApiError(403, f"Счет {body[field]} не принадлежит клиенту", "ACCESS_DENIED")
    st["seq"] += 1
    now = bank.now()
    doc = {"id": f"Z{9000 + st['seq']}", "number": f"З-{9000 + st['seq']}", "client_id": cid, "type": kind,
           "title": str(body.get("title") or TITLES[kind]), "details": dict(body.get("details") or {}), "amount": body.get("amount"),
           "currency": body.get("currency") or "BYN", "from_iban": body.get("from_iban"), "to_iban": body.get("to_iban"),
           "purpose": str(body.get("purpose") or ""), "status": "AWAITING_SIGNATURE", "created_at": now.isoformat(),
           "updated_at": now.isoformat(), "history": [{"status": "AWAITING_SIGNATURE", "at": now.isoformat()}]}  # fmt: skip
    st["docs"][doc["id"]] = doc
    st["keys"][(cid, key)] = (same, doc["id"])
    return doc


def own_doc(bank: TzBank, cid: int, doc_id: str) -> dict[str, Any]:
    doc = state(bank)["docs"].get(doc_id)
    if doc is None or doc["client_id"] != cid:
        raise ApiError(404, f"Документ id={doc_id} не найден")
    return doc


def _move(bank: TzBank, doc: dict[str, Any], status: str) -> None:
    now = bank.now().isoformat()
    doc["status"], doc["updated_at"] = status, now
    doc["history"].append({"status": status, "at": now})


def send_code(bank: TzBank, cid: int, doc_id: str) -> dict[str, Any]:
    import secrets
    import uuid

    doc = own_doc(bank, cid, doc_id)
    if doc["status"] != "AWAITING_SIGNATURE":
        raise ApiError(409, f"Документ id={doc_id} не ждёт подписи")
    code, challenge = f"{secrets.randbelow(10**6):06d}", str(uuid.uuid4())
    expires = bank.now() + timedelta(minutes=5)
    state(bank)["codes"][doc_id] = {"challenge": challenge, "code": code, "expires": expires, "left": OTP_ATTEMPTS, "digest": _digest(doc)}
    text = f"Код {code}. {doc['title']}, документ № {doc['number']}. Никому не сообщайте код."
    bank.phone.setdefault(cid, []).append({"id": challenge, "receivedAt": bank.now().isoformat(), "text": text, "code": code,
                                           "documentId": doc_id})  # fmt: skip
    return {"challengeId": challenge, "documentId": doc_id, "expiresAt": expires.isoformat(), "attemptsLeft": OTP_ATTEMPTS}


def sign_doc(bank: TzBank, cid: int, doc_id: str, code: str) -> dict[str, Any]:
    import hmac

    doc = own_doc(bank, cid, doc_id)
    if doc["status"] != "AWAITING_SIGNATURE":
        raise ApiError(409, f"Документ id={doc_id} нельзя подписать: статус {doc['status']}")
    codes = state(bank)["codes"]
    sent = codes.get(doc_id)
    if sent is None:
        raise ApiError(422, "Код подтверждения не запрашивался или уже использован")
    if bank.now() > sent["expires"]:
        del codes[doc_id]
        raise ApiError(422, "Срок действия кода подтверждения истёк")
    if sent["digest"] != _digest(doc):
        del codes[doc_id]
        raise ApiError(422, "Документ изменён после выдачи кода подтверждения")
    if not hmac.compare_digest(str(sent["code"]), str(code or "").strip()):
        sent["left"] -= 1
        if sent["left"] <= 0:
            del codes[doc_id]
            raise ApiError(422, "Неверный код подтверждения: попытки исчерпаны")
        raise ApiError(422, f"Неверный код подтверждения, осталось попыток: {sent['left']}")
    del codes[doc_id]
    _move(bank, doc, "ACCEPTED")
    return doc


def install(app: FastAPI, api: str, who: Any, same_client: Any, bank_of: Any, as_int: Any, internal: str = "/internal/v1") -> None:
    """Точки дополнения по тому же пропуску и с тем же X-Request-ID, что и семь запросов ТЗ. Заявки создаёт пропуск
    с правом документов, подписывает — пропуск подписи (его интерфейс выдаёт по нажатию человека)."""

    def key_of(request: Request) -> str:
        import uuid

        key = request.headers.get("x-idempotency-key") or ""
        try:
            return str(uuid.UUID(key)).lower()
        except ValueError as exc:
            raise ApiError(400, "Отсутствует обязательный заголовок X-Idempotency-Key (UUID)") from exc

    async def body_of(request: Request) -> dict[str, Any]:
        import json

        try:
            body = json.loads(await request.body() or b"null")
        except ValueError as exc:
            raise ApiError(400, "Некорректный синтаксис JSON") from exc
        if not isinstance(body, dict):
            raise ApiError(400, "Тело запроса — объект JSON")
        return body

    def mine(request: Request, client_id: str, scope: str) -> tuple[TzBank, int]:
        claims = who(request, scope)
        cid = as_int(client_id, "id")
        same_client(claims, cid)
        return bank_of(claims), cid

    @app.post(api + "/clients/{client_id}/ext/documents")
    async def ext_create(client_id: str, request: Request) -> JSONResponse:
        bank, cid = mine(request, client_id, "draft")
        return JSONResponse(create_doc(bank, cid, await body_of(request), key_of(request)), status_code=201)

    @app.get(api + "/clients/{client_id}/ext/documents")
    async def ext_list(client_id: str, request: Request) -> JSONResponse:
        bank, cid = mine(request, client_id, "docs")
        kind = request.query_params.get("type")
        docs = [d for d in state(bank)["docs"].values() if d["client_id"] == cid and (not kind or d["type"] == kind)]
        return JSONResponse(sorted(docs, key=lambda d: d["created_at"], reverse=True))

    @app.get(api + "/clients/{client_id}/ext/documents/{doc_id}")
    async def ext_get(client_id: str, doc_id: str, request: Request) -> JSONResponse:
        bank, cid = mine(request, client_id, "docs")
        return JSONResponse(own_doc(bank, cid, doc_id))

    @app.post(api + "/clients/{client_id}/ext/documents/{doc_id}/cancel")
    async def ext_cancel(client_id: str, doc_id: str, request: Request) -> JSONResponse:
        bank, cid = mine(request, client_id, "draft")
        doc = own_doc(bank, cid, doc_id)
        if doc["status"] not in ("AWAITING_SIGNATURE", "DRAFT"):
            raise ApiError(409, f"Документ id={doc_id} уже не отменить: статус {doc['status']}")
        _move(bank, doc, "CANCELLED")
        return JSONResponse(doc)

    @app.post(internal + "/clients/{client_id}/ext/documents/{doc_id}/otp")
    async def ext_otp(client_id: str, doc_id: str, request: Request) -> JSONResponse:
        bank, cid = mine(request, client_id, "sign")
        return JSONResponse(send_code(bank, cid, doc_id))

    @app.post(api + "/clients/{client_id}/ext/documents/{doc_id}/sign")
    async def ext_sign(client_id: str, doc_id: str, request: Request) -> JSONResponse:
        bank, cid = mine(request, client_id, "sign")
        key_of(request)
        body = await body_of(request)
        return JSONResponse(sign_doc(bank, cid, doc_id, str(body.get("signature") or "")))

    @app.get(api + "/clients/{client_id}/ext/{what}")
    async def ext(client_id: str, what: str, request: Request) -> JSONResponse:
        claims = who(request, "read")
        cid = as_int(client_id, "id")
        same_client(claims, cid)
        if what not in WHAT:
            raise ApiError(404, f"Нет такого раздела: {what}")
        return JSONResponse(build(bank_of(claims), cid, what))
