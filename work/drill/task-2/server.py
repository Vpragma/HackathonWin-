"""Стенд «Банка Птичь» — имитация для партнёров. Все люди, компании, счета и суммы вымышлены.

    set PTICH_PORT=8340            # порт, по умолчанию 8340
    python server.py               # адрес API: http://127.0.0.1:8340/api/business/v3

Данные живут в памяти: перезапуск возвращает всё к началу. Пропуска тестовых клиентов — в TASK.md. Телефон клиента
(сюда приходит ПИН): GET /phone с пропуском подписи — это не часть API, а замена SMS на стенде.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import secrets
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

MINSK = timezone(timedelta(hours=3))
BASE = "/api/business/v3"
BIC, OTHER_BIC, BUDGET_BIC = "XPTCBY2X", "XBORBY2X", "XKAZBY2X"
BANKS = {BIC: "Банк Птичь", OTHER_BIC: "Банк «Бор»", BUDGET_BIC: "Учебное казначейство"}
SINGLE_LIMIT = 1_000_000  # 10 000,00 BYN за одно поручение
STEP = timedelta(seconds=2)  # ENDORSED → IN_PROCESS → SETTLED
LIFETIME = timedelta(days=5)

TOKENS = {  # пропуск → (клиент, чтение и подготовка или подпись)
    "ptich-read-luzan-4417": ("C-204417", "client"),
    "ptich-sign-luzan-4417": ("C-204417", "signer"),
    "ptich-read-zubko-8820": ("C-208820", "client"),
    "ptich-sign-zubko-8820": ("C-208820", "signer"),
}


def now() -> datetime:
    return datetime.now(UTC).astimezone(MINSK)


def utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def iban(code: str, tail: int) -> str:
    bban = f"{code}3012{tail:016d}"
    digits = "".join(str(int(ch, 36)) for ch in bban + "BY00")
    return f"BY{98 - int(digits) % 97:02d}{bban}"


class Problem(Exception):
    def __init__(self, status: int, code: str, title: str, detail: str = "", **extra: Any) -> None:
        self.body = {"type": f"urn:ptich:problem:{code.lower()}", "title": title, "status": status, "code": code,
                     "detail": detail, **extra}  # fmt: skip


NOT_FOUND = ("P-1003", "Не найдено", "Такого объекта нет")


class OrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fromWalletId: str  # noqa: N815
    partnerId: str  # noqa: N815
    valueKop: int = Field(ge=1)  # noqa: N815
    currencyCode: str = Field(min_length=3, max_length=3)  # noqa: N815
    narrative: str = Field(min_length=3, max_length=210)
    rush: bool = False
    executeMoment: datetime | None = None  # noqa: N815


class Endorsement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    digest: str
    pin: str


# --- данные ---------------------------------------------------------------------------------------------------------
class Bank:
    def __init__(self) -> None:
        rnd = random.Random(4417)  # noqa: S311 — учебные данные
        start = now().replace(hour=0, minute=0, second=0, microsecond=0)
        self.clients = {
            "C-204417": {"clientCode": "C-204417", "legalName": "Индивидуальный предприниматель Лузан Вера Аркадьевна",
                         "displayName": "ИП Лузан В. А.", "payerNumber": "993104417"},
            "C-208820": {"clientCode": "C-208820", "legalName": "Индивидуальный предприниматель Зубко Павел Ильич",
                         "displayName": "ИП Зубко П. И.", "payerNumber": "993108820"},
        }  # fmt: skip
        self.wallets: list[dict[str, Any]] = [
            self.wallet("C-204417", "W-1001", "Основной счёт", "BYN", "CURRENT", 1001, True),
            self.wallet("C-204417", "W-1002", "Счёт в долларах", "USD", "FOREIGN", 1002, False),
            self.wallet("C-204417", "W-1003", "Накопительный", "BYN", "SAVINGS", 1003, False),
            self.wallet("C-208820", "W-2001", "Основной счёт", "BYN", "CURRENT", 2001, True),
        ]
        self.target = {"W-1001": 731_845, "W-1002": 64_000, "W-1003": 300_000, "W-2001": 118_230}
        self.partners: list[dict[str, Any]] = []
        for code, title, unp, bic, kind in (
            ("P-301", "ООО «Ясень»", "993200301", OTHER_BIC, "COMPANY"),
            ("P-302", "ООО «Ясень-Торг»", "993200302", OTHER_BIC, "COMPANY"),
            ("P-303", "ИП Лапицкий Олег Ильич", "993200303", BIC, "ENTREPRENEUR"),
            ("P-304", "ЧУП «Сладкий цех»", "993200304", OTHER_BIC, "COMPANY"),
            ("P-305", "ООО «Мельник»", "993200305", OTHER_BIC, "COMPANY"),
            ("P-306", "ООО «Связь Полесья»", "993200306", OTHER_BIC, "COMPANY"),
            ("P-307", "ООО «Тёплый дом»", "993200307", BIC, "COMPANY"),
            ("P-308", "Инспекция МНС по Мозырскому району", "993200308", BUDGET_BIC, "BUDGET"),
            ("P-309", "Отдел ФСЗН Мозырского района", "993200309", BUDGET_BIC, "BUDGET"),
            ("P-310", "ООО «Новая печь»", "993200310", OTHER_BIC, "COMPANY"),
        ):
            self.partners.append(self.partner("C-204417", code, title, unp, bic, kind))
        self.partners.append(self.partner("C-208820", "P-901", "ООО «Автолес»", "993200901", OTHER_BIC, "COMPANY"))
        self.entries: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.keys: dict[tuple[str, str], tuple[str, str]] = {}
        self.pins: dict[str, tuple[str, datetime]] = {}
        self.phone: dict[str, list[dict[str, Any]]] = {}
        self.order_no = 4000
        self.calls: list[str] = []  # что у банка спрашивали: «POST /payment-orders»
        for days in range(74, 0, -1):
            day = start - timedelta(days=days)
            if day.weekday() < 6:
                self.entry("W-1001", day, 9, "IN", rnd.randint(9_000, 42_000), None, "Терминал 04",
                           f"Выручка по картам за {day - timedelta(days=1):%d.%m.%Y}")  # fmt: skip
            if day.weekday() == 1:
                self.paid("P-305", day, rnd.randint(18_000, 64_000), f"Мука и дрожжи, накладная № {700 + days}")
            if day.weekday() == 4:
                self.paid("P-304", day, rnd.randint(12_000, 30_000), f"Начинки, заявка № {200 + days}")
            if day.day == 5:
                self.paid("P-303", day, 95_000, "Аренда помещения по договору № 7")
            if day.day == 10:
                self.paid("P-306", day, 5_490, "Интернет и телефон")
            if day.day == 12:
                self.paid("P-307", day, rnd.randint(21_000, 38_000), "Отопление и вода")
            if day.day == 20:
                self.paid("P-308", day, 41_300, "Подоходный налог за месяц")
                self.paid("P-309", day, 28_700, "Взносы за работников")
            if day.day == 15:
                self.paid("P-301", day, rnd.randint(40_000, 90_000), "Упаковка, счёт № Я-" + str(100 + days))
            if day.day == 1:
                self.entry("W-1001", day, 0, "OUT", 1_250, None, "Банк Птичь", "Обслуживание счёта за месяц")
            if day.day == 25:
                self.entry("W-1002", day, 12, "IN", 16_000, None, "Pastry Export Ltd", "Payment under contract 4")
        self.entry("W-2001", start - timedelta(days=3), 11, "IN", 52_000, None, "ООО «Автолес»", "Оплата по акту № 3")
        for w, target in self.target.items():
            moved = sum(e["valueKop"] * (1 if e["side"] == "IN" else -1) for e in self.entries if e["walletId"] == w)
            next(x for x in self.wallets if x["id"] == w)["_opening"] = target - moved
        two = start - timedelta(days=2) + timedelta(hours=15)
        self.order("C-204417", "W-1001", "P-304", 24_600, "Начинки, заявка № 199", two, "PREPARED")
        bad = self.order("C-204417", "W-1001", "P-310", 310_000, "Печь ротационная, аванс", two, "DECLINED")
        bad["declineCode"], bad["declineText"] = "P-2002", "Счёт получателя закрыт"

    @staticmethod
    def wallet(client: str, wid: str, label: str, cur: str, kind: str, tail: int, main: bool) -> dict[str, Any]:
        return {"_client": client, "_opening": 0, "id": wid, "label": label, "accountNumber": iban("XPTC", tail),
                "currencyCode": cur, "kind": kind, "stage": "OPEN", "main": main}  # fmt: skip

    @staticmethod
    def partner(client: str, code: str, title: str, unp: str, bic: str, kind: str) -> dict[str, Any]:
        return {"_client": client, "id": code, "title": title, "payerNumber": unp,
                "accountNumber": iban(bic[:4], int(code[2:])), "bankCode": bic, "bankTitle": BANKS[bic], "kind": kind}

    def entry(self, wid: str, day: datetime, hour: int, side: str, value: int, partner: str | None, name: str,
              text: str, ref: str | None = None) -> None:  # fmt: skip
        moment = day if hour < 0 else day + timedelta(hours=hour, minutes=len(self.entries) % 50)
        self.entries.append({
            "id": f"E-{len(self.entries) + 1:06d}", "walletId": wid, "moment": utc(moment), "side": side,
            "valueKop": value, "currencyCode": "USD" if wid == "W-1002" else "BYN", "partnerId": partner,
            "partnerName": name, "narrative": text, "orderId": ref,
        })  # fmt: skip

    def paid(self, code: str, day: datetime, value: int, text: str) -> None:
        p = next(x for x in self.partners if x["id"] == code)
        order = self.order("C-204417", "W-1001", code, value, text, day + timedelta(hours=13), "SETTLED")
        self.entry("W-1001", day, 13, "OUT", value, code, p["title"], text, order["id"])
        if order["feeKop"]:
            self.entry("W-1001", day, 13, "OUT", order["feeKop"], None, "Банк Птичь", "Комиссия банка",
                       order["id"])  # fmt: skip

    def order(self, client: str, wid: str, code: str, value: int, text: str, at: datetime, stage: str,
              rush: bool = False) -> dict[str, Any]:  # fmt: skip
        p = next(x for x in self.partners if x["id"] == code and x["_client"] == client)
        fee = 0 if p["bankCode"] in (BIC, BUDGET_BIC) else min(2_500, max(80, (value * 15 + 9_999) // 10_000))
        self.order_no += 1
        item = {
            "_client": client, "_step": None, "id": "PO-" + secrets.token_hex(4), "orderNo": self.order_no,
            "stage": stage, "fromWalletId": wid, "_partner": code, "valueKop": value, "feeKop": fee,
            "totalKop": value + fee, "currencyCode": "BYN", "narrative": text, "rush": rush,
            "createdMoment": at.isoformat(), "changedMoment": at.isoformat(),
            "expiresMoment": (at + LIFETIME).isoformat() if stage in ("PREPARED", "PIN_SENT") else None,
            "declineCode": None, "declineText": None,
        }  # fmt: skip
        raw = json.dumps([item["id"], wid, code, value, fee, text, rush], ensure_ascii=False)
        item["digest"] = hashlib.sha256(raw.encode()).hexdigest()[:24]
        self.orders.append(item)
        return item

    # --- что видно клиенту ---
    def partner_view(self, p: dict[str, Any]) -> dict[str, Any]:
        done = [o for o in self.orders if o["_partner"] == p["id"] and o["_client"] == p["_client"]
                and o["stage"] == "SETTLED"]  # fmt: skip
        values = sorted(o["valueKop"] for o in done)
        return {**{k: v for k, v in p.items() if not k.startswith("_")}, "ordersCount": len(done),
                "lastOrderMoment": max((o["createdMoment"] for o in done), default=None),
                "typicalKop": values[len(values) // 2] if values else None}  # fmt: skip

    def order_view(self, o: dict[str, Any]) -> dict[str, Any]:
        self.move(o)
        p = next(x for x in self.partners if x["id"] == o["_partner"] and x["_client"] == o["_client"])
        return {**{k: v for k, v in o.items() if not k.startswith("_")}, "partner": self.partner_view(p)}

    def funds(self, w: dict[str, Any]) -> dict[str, Any]:
        for o in self.orders:
            self.move(o)
        ledger = w["_opening"] + sum(
            e["valueKop"] * (1 if e["side"] == "IN" else -1) for e in self.entries if e["walletId"] == w["id"]
        )
        held = sum(o["totalKop"] for o in self.orders
                   if o["fromWalletId"] == w["id"] and o["stage"] in ("ENDORSED", "IN_PROCESS"))  # fmt: skip
        return {"walletId": w["id"], "balanceKop": ledger, "heldKop": held, "freeKop": ledger - held,
                "currencyCode": w["currencyCode"], "moment": now().isoformat(timespec="seconds")}  # fmt: skip

    def stage(self, o: dict[str, Any], stage: str) -> None:
        o["stage"], o["changedMoment"] = stage, now().isoformat(timespec="seconds")
        o["_step"] = now() + STEP if stage in ("ENDORSED", "IN_PROCESS") else None
        if stage not in ("PREPARED", "PIN_SENT"):
            o["expiresMoment"] = None

    def move(self, o: dict[str, Any]) -> None:
        """Поручение движется само: просрочено — OUTDATED, подписано — в обработку, из обработки — проведено."""
        if o["stage"] in ("PREPARED", "PIN_SENT") and o["expiresMoment"] < now().isoformat():
            self.stage(o, "OUTDATED")
        while o["_step"] is not None and o["_step"] <= now():
            if o["stage"] == "ENDORSED":
                due = o["_step"] + STEP
                self.stage(o, "IN_PROCESS")
                o["_step"] = due
                continue
            w = next(x for x in self.wallets if x["id"] == o["fromWalletId"])
            o["_step"] = None
            if self.funds(w)["balanceKop"] < o["totalKop"]:
                o["declineCode"], o["declineText"] = "P-2001", "Не хватило денег с учётом комиссии"
                self.stage(o, "DECLINED")
                return
            p = next(x for x in self.partners if x["id"] == o["_partner"] and x["_client"] == o["_client"])
            self.stage(o, "SETTLED")
            self.entry(o["fromWalletId"], now(), -1, "OUT", o["valueKop"], o["_partner"], p["title"], o["narrative"],
                       o["id"])  # fmt: skip
            if o["feeKop"]:
                self.entry(o["fromWalletId"], now(), -1, "OUT", o["feeKop"], None, "Банк Птичь", "Комиссия банка",
                           o["id"])  # fmt: skip


# --- сервис ---------------------------------------------------------------------------------------------------------
def create_app() -> FastAPI:
    app = FastAPI(title="Банк Птичь — стенд", docs_url=None, redoc_url=None, openapi_url=None)
    bank = Bank()
    app.state.bank = bank

    @app.exception_handler(Problem)
    async def _problem(_: Request, exc: Problem) -> JSONResponse:
        return JSONResponse(exc.body, status_code=exc.body["status"], media_type="application/problem+json",
                            headers={"Retry-After": "1"} if exc.body["status"] == 503 else None)  # fmt: skip

    @app.exception_handler(RequestValidationError)
    async def _bad(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        field = next((str(x) for x in reversed(first.get("loc", ())) if x not in ("body", "query", "path")), None)
        err = Problem(422, "P-1012", "Ошибка в полях", str(first.get("type", "")), field=field)
        return await _problem(_, err)

    @app.middleware("http")
    async def _log(request: Request, call_next: Any) -> Any:
        bank.calls.append(f"{request.method} {request.url.path.removeprefix(BASE)}")
        return await call_next(request)

    def who(token: str | None, scope: str) -> str:
        found = TOKENS.get(token or "")
        if found is None or found[1] != scope:
            raise Problem(401, "P-1001", "Пропуск не подходит")
        if scope == "client" and os.environ.get("PTICH_DOWN") == "1":
            raise Problem(503, "P-1099", "Банк временно недоступен")
        return found[0]

    def mine(rows: list[dict[str, Any]], key: str, value: str, client: str) -> dict[str, Any]:
        for row in rows:
            if row[key] == value and row["_client"] == client:
                return row
        raise Problem(404, *NOT_FOUND)

    def page(rows: list[Any], no: int, size: int) -> dict[str, Any]:
        if no < 1 or not 1 <= size <= 50:
            raise Problem(422, "P-1012", "Ошибка в полях", "pageNo от 1, pageSize от 1 до 50", field="pageNo")
        return {"content": rows[(no - 1) * size : no * size], "pageNo": no, "totalItems": len(rows),
                "totalPages": max(1, -(-len(rows) // size))}  # fmt: skip

    def moment(value: str | None, name: str) -> datetime | None:
        if value is None:
            return None
        try:
            got = datetime.fromisoformat(value.replace(" ", "+"))
        except ValueError as exc:
            raise Problem(422, "P-1012", "Ошибка в полях", "Нужно время по RFC 3339", field=name) from exc
        if got.tzinfo is None:
            raise Problem(422, "P-1012", "Ошибка в полях", "У времени нет часового пояса", field=name)
        return got

    def journal(wid: str, since: datetime | None, till: datetime | None) -> list[dict[str, Any]]:
        rows = [e for e in bank.entries if e["walletId"] == wid
                and (since is None or datetime.fromisoformat(e["moment"]) >= since)
                and (till is None or datetime.fromisoformat(e["moment"]) < till)]  # fmt: skip
        return sorted(rows, key=lambda e: (e["moment"], e["id"]), reverse=True)

    Client = Header(default=None, alias="X-Client-Token")
    Signer = Header(default=None, alias="X-Signer-Token")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get(BASE + "/self")
    def whoami(x: str | None = Client) -> dict[str, Any]:
        return bank.clients[who(x, "client")]

    @app.get(BASE + "/wallets")
    def wallets(x: str | None = Client, pageNo: int = 1, pageSize: int = 20) -> dict[str, Any]:  # noqa: N803
        client = who(x, "client")
        rows = [{k: v for k, v in w.items() if not k.startswith("_")} for w in bank.wallets if w["_client"] == client]
        return page(rows, pageNo, pageSize)

    @app.get(BASE + "/wallets/{wallet_id}/funds")
    def funds(wallet_id: str, x: str | None = Client) -> dict[str, Any]:
        return bank.funds(mine(bank.wallets, "id", wallet_id, who(x, "client")))

    @app.get(BASE + "/wallets/{wallet_id}/journal")
    def entries(wallet_id: str, x: str | None = Client, fromMoment: str | None = None,  # noqa: N803
                tillMoment: str | None = None, side: str | None = None, partnerId: str | None = None,  # noqa: N803
                find: str | None = None, pageNo: int = 1, pageSize: int = 20) -> dict[str, Any]:  # noqa: N803
        w = mine(bank.wallets, "id", wallet_id, who(x, "client"))
        bank.funds(w)
        rows = journal(w["id"], moment(fromMoment, "fromMoment"), moment(tillMoment, "tillMoment"))
        if side not in (None, "IN", "OUT"):
            raise Problem(422, "P-1012", "Ошибка в полях", "IN или OUT", field="side")
        rows = [e for e in rows if (side is None or e["side"] == side)
                and (partnerId is None or e["partnerId"] == partnerId)
                and (not find or find.lower() in f"{e['narrative']} {e['partnerName']}".lower())]  # fmt: skip
        return page(rows, pageNo, pageSize)

    @app.get(BASE + "/wallets/{wallet_id}/extract")
    def extract(wallet_id: str, sinceMoment: str, tillMoment: str, x: str | None = Client) -> dict[str, Any]:  # noqa: N803
        w = mine(bank.wallets, "id", wallet_id, who(x, "client"))
        bank.funds(w)
        since, till = moment(sinceMoment, "sinceMoment"), moment(tillMoment, "tillMoment")
        if since >= till:
            raise Problem(422, "P-1012", "Ошибка в полях", "Начало периода не раньше конца", field="sinceMoment")

        def total(rows: list[dict[str, Any]], side: str) -> int:
            return sum(e["valueKop"] for e in rows if e["side"] == side)

        before, rows = journal(w["id"], None, since), journal(w["id"], since, till)
        opening = w["_opening"] + total(before, "IN") - total(before, "OUT")
        came, gone = total(rows, "IN"), total(rows, "OUT")
        return {"walletId": w["id"], "sinceMoment": sinceMoment, "tillMoment": tillMoment, "openingKop": opening,
                "currencyCode": w["currencyCode"], "inKop": came, "outKop": gone, "closingKop": opening + came - gone,
                "preparedMoment": now().isoformat(timespec="seconds"), "entries": rows}  # fmt: skip

    @app.get(BASE + "/partners")
    def partners(x: str | None = Client, find: str | None = None, pageNo: int = 1,  # noqa: N803
                 pageSize: int = 20) -> dict[str, Any]:  # noqa: N803
        client = who(x, "client")
        rows = [bank.partner_view(p) for p in bank.partners if p["_client"] == client
                and (not find or find.lower() in p["title"].lower() or find == p["payerNumber"])]  # fmt: skip
        return page(rows, pageNo, pageSize)

    @app.get(BASE + "/payment-orders")
    def orders(x: str | None = Client, stage: str | None = None, orderNo: int | None = None,  # noqa: N803
               pageNo: int = 1, pageSize: int = 20) -> dict[str, Any]:  # noqa: N803
        client = who(x, "client")
        rows = [bank.order_view(o) for o in bank.orders if o["_client"] == client]
        rows = [o for o in rows if (stage is None or o["stage"] == stage) and orderNo in (None, o["orderNo"])]
        return page(sorted(rows, key=lambda o: o["orderNo"], reverse=True), pageNo, pageSize)

    @app.post(BASE + "/payment-orders", status_code=201)
    def prepare(body: OrderRequest, x: str | None = Client,
                key: str | None = Header(default=None, alias="X-Request-Key")) -> Any:  # fmt: skip
        client = who(x, "client")
        if not key or len(key) > 64:
            raise Problem(422, "P-1012", "Ошибка в полях", "Нужен ключ повтора до 64 знаков", field="X-Request-Key")
        print_ = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
        if (client, key) in bank.keys:
            ref, was = bank.keys[(client, key)]
            if was != print_:
                raise Problem(409, "P-1030", "Ключ повтора занят другим телом")
            return bank.order_view(mine(bank.orders, "id", ref, client))
        w = mine(bank.wallets, "id", body.fromWalletId, client)
        p = mine(bank.partners, "id", body.partnerId, client)
        if w["stage"] != "OPEN":
            raise Problem(409, "P-1005", "Счёт заморожен")
        if body.currencyCode != "BYN" or w["currencyCode"] != "BYN":
            raise Problem(422, "P-1012", "Ошибка в полях", "Поручения — только в BYN", field="currencyCode")
        if body.executeMoment is not None and body.executeMoment.tzinfo is None:
            raise Problem(422, "P-1012", "Ошибка в полях", "У времени нет часового пояса", field="executeMoment")
        if body.valueKop > SINGLE_LIMIT:
            raise Problem(422, "P-1010", "Превышен предел одного поручения", field="valueKop", limitKop=SINGLE_LIMIT)
        for o in bank.orders:
            if (o["_client"], o["_partner"], o["valueKop"], o["narrative"]) == (
                client, p["id"], body.valueKop, body.narrative,
            ) and o["stage"] in ("PREPARED", "PIN_SENT", "ENDORSED", "IN_PROCESS"):  # fmt: skip
                raise Problem(409, "P-1015", "Такое поручение уже есть", orderId=o["id"])
        order = bank.order(client, w["id"], p["id"], body.valueKop, body.narrative,
                           now().replace(microsecond=0), "PREPARED", body.rush)  # fmt: skip
        free = bank.funds(w)["freeKop"]
        if order["totalKop"] > free:
            bank.orders.remove(order)
            raise Problem(422, "P-1007", "Не хватает денег", field="valueKop", availableKop=free,
                          requiredKop=order["totalKop"], feeKop=order["feeKop"])  # fmt: skip
        bank.keys[(client, key)] = (order["id"], print_)
        return bank.order_view(order)

    @app.get(BASE + "/payment-orders/{order_ref}")
    def one(order_ref: str, x: str | None = Client, signer: str | None = Signer) -> dict[str, Any]:
        client = who(signer, "signer") if signer else who(x, "client")  # перед подписью поручение видит и подписант
        return bank.order_view(mine(bank.orders, "id", order_ref, client))

    @app.post(BASE + "/payment-orders/{order_ref}/withdrawal")
    def withdraw(order_ref: str, x: str | None = Client) -> dict[str, Any]:
        o = mine(bank.orders, "id", order_ref, who(x, "client"))
        bank.move(o)
        if o["stage"] not in ("PREPARED", "PIN_SENT"):
            raise Problem(409, "P-1020", "Поручение уже нельзя отменить", o["stage"])
        bank.pins.pop(o["id"], None)
        bank.stage(o, "WITHDRAWN")
        return bank.order_view(o)

    @app.post(BASE + "/payment-orders/{order_ref}/pin", status_code=202)
    def ask_pin(order_ref: str, x: str | None = Signer) -> dict[str, Any]:
        o = mine(bank.orders, "id", order_ref, who(x, "signer"))
        bank.move(o)
        if o["stage"] not in ("PREPARED", "PIN_SENT"):
            raise Problem(409, "P-1020", "Поручение не ждёт подписи", o["stage"])
        pin, till = f"{secrets.randbelow(10_000):04d}", now() + timedelta(minutes=5)
        bank.pins[o["id"]] = (pin, till)
        bank.phone.setdefault(o["_client"], []).append({"orderId": o["id"], "pin": pin})
        bank.stage(o, "PIN_SENT")
        return {"ticket": secrets.token_hex(6), "orderId": o["id"], "validTill": till.isoformat(timespec="seconds")}

    @app.post(BASE + "/payment-orders/{order_ref}/endorsement")
    def endorse(order_ref: str, body: Endorsement, x: str | None = Signer) -> dict[str, Any]:
        o = mine(bank.orders, "id", order_ref, who(x, "signer"))
        bank.move(o)
        if o["stage"] != "PIN_SENT":
            raise Problem(409, "P-1020", "Поручение не ждёт ПИН", o["stage"])
        pin, till = bank.pins.get(o["id"], ("", now()))
        if body.digest != o["digest"] or body.pin != pin or till <= now():
            raise Problem(422, "P-1040", "ПИН не подошёл или истёк", field="pin")
        bank.pins.pop(o["id"])
        bank.stage(o, "ENDORSED")
        return bank.order_view(o)

    @app.get("/phone")
    def phone(x: str | None = Signer) -> dict[str, Any]:
        """Телефон клиента на стенде: сюда приходит ПИН вместо SMS."""
        return {"messages": list(reversed(bank.phone.get(who(x, "signer"), [])))}

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("PTICH_PORT") or 8340), log_level="warning")
