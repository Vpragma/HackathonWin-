"""Данные и состояние банка из ТЗ: клиенты, остатки, контрагенты и документы организаторов — как есть, из файлов.

Правила — из описаний API (`work/tz/text/`). Где описание молчит, решение записано здесь же словом «Допущение»:
его надо сверить с организаторами, а не считать фактом.

- Допущение: коды статусов «Черновик» и «Отклонен» в описании не названы — взяты 17000 и 17050. Переходник узнаёт
  статус и по коду, и по названию.
- Допущение: в черновом наборе организаторов контрольная сумма IBAN не проверяется, только маска (BY + 26 знаков):
  там двенадцать счетов с неверной контрольной суммой, включая счета главного клиента. В своём наборе (`data-v2`) все
  счета верные — и банк проверяет разряды: неверный счёт — отказ 422.
- Допущение: поступление — документ в списке клиента, где получатель — счёт клиента, а плательщик — контрагент (в
  своём наборе; в черновом наборе организаторов поступлений нет).
- Допущение: остаток уменьшается, когда документ исполнен; исполнение — через `processing_delay_ms` после подписи.
- Допущение: признак «избранное» можно менять у документа в любом статусе (реквизиты при этом не трогаются).
- Отмены и удаления документа в API нет: черновик очищают тем же PATCH (значение `null`).
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import re
import secrets
import uuid
from collections import deque
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from apps.common.clock import MINSK, Clock
from apps.common.requisites_check import iban_checksum_ok

IBAN_RE = re.compile(r"BY\d{2}[A-Z0-9]{24}")
BIC_RE = re.compile(r"[A-Z0-9]{8}(?:[A-Z0-9]{3})?")
DOC_DATE_RE = re.compile(r"\d{2}\.\d{2}\.\d{4}")
MONEY_RE = re.compile(r"\d{1,13}(?:\.\d{1,2})?")

DRAFT, READY, SECOND, ACCEPTED, EXECUTED, REJECTED = 17000, 17010, 17015, 17020, 17041, 17050
STATUSES: dict[int, dict[str, Any]] = {
    DRAFT: {"id": DRAFT, "name": "Черновик", "iconName": "InProgress", "statusColor": "#8E8E93"},
    READY: {"id": READY, "name": "Готов к подписанию", "iconName": "InProgress", "statusColor": "#F5A623"},
    SECOND: {"id": SECOND, "name": "Ожидает вторую подпись", "iconName": "InProgress", "statusColor": "#F5A623"},
    ACCEPTED: {"id": ACCEPTED, "name": "Принят банком", "iconName": "InProgress", "statusColor": "#2B7DE9"},
    EXECUTED: {"id": EXECUTED, "name": "Исполнен", "iconName": "Success", "statusColor": "#21A19A"},
    REJECTED: {"id": REJECTED, "name": "Отклонен", "iconName": "Error", "statusColor": "#E5484D"},
}

A_AMOUNT = "COMMON_COLUMNS_AMOUNT"
A_PURPOSE = "PAYMENT_PURPOSE"
A_ACCOUNT = "COMMON_COLUMNS_CUSTOMER_ACCOUNT"
A_CURRENCY = "COMMON_COLUMNS_CUSTOMER_CURRENCY_CODE"
A_UNP = "COMMON_COLUMNS_CUSTOMER_UNP"
A_DATE = "COMMON_COLUMNS_DOC_DATE"
A_NUMBER = "COMMON_COLUMNS_DOC_NUMBER"
A_REFERENCE = "COMMON_COLUMNS_DOC_REFERENCE"
A_PAYEE = "COMMON_COLUMNS_CONTRAGENT"
A_PAYEE_UNP = "COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"
A_PAYEE_ACCOUNT = "COMMON_COLUMNS_CONTRAGENT_ACCOUNT"
A_PAYEE_BANK = "CONTRAGENT_BANK_NAME"
A_PAYEE_BIC = "COMMON_COLUMNS_CONTRAGENT_BANK_BIC"
A_PAYEE_COUNTRY = "COMMON_COLUMNS_CONTRAGENT_BANK_COUNTRY_CODE"
A_RECEIVED = "COMMON_COLUMNS_DATE_RECEIVED"
A_EXECUTED = "COMMON_COLUMNS_DATE_EXECUTION"

# Реквизиты, которые принимает PATCH (перечень из описания «Заполнение документа»).
EDITABLE: tuple[str, ...] = (
    "PAYMENT_TYPE", "PAYMENT_URGENCY", "CHARGES_TYPE", A_DATE, A_NUMBER, A_ACCOUNT, A_CURRENCY, A_AMOUNT, A_PURPOSE,
    A_PAYEE, A_PAYEE_UNP, A_PAYEE_ACCOUNT, A_PAYEE_BANK, A_PAYEE_BIC, A_PAYEE_COUNTRY,
)  # fmt: skip
READ_ONLY: tuple[str, ...] = (A_UNP, A_REFERENCE, A_RECEIVED, A_EXECUTED)
# Без чего документ не «Готов к подписанию».
REQUIRED: tuple[tuple[str, str], ...] = (
    (A_ACCOUNT, "счёт списания"),
    (A_AMOUNT, "сумма"),
    (A_PURPOSE, "назначение платежа"),
    (A_PAYEE, "получатель"),
    (A_PAYEE_UNP, "УНП получателя"),
    (A_PAYEE_ACCOUNT, "счёт получателя"),
    (A_PAYEE_BIC, "БИК банка получателя"),
)
DOC_TYPES = ("PAYDOCBY",)
SERVICE_TYPES = ("MOBILE_CLIENT", "INTERNET_CLIENT")
SIGN_TYPES = ("OTP_SMS", "GOS_ECP")
ENDPOINTS = ("client", "balance", "counterparties", "documents", "create", "fill", "sign")
WRITES = ("create", "fill", "sign")  # «пусто» у записи не бывает: такого ответа у этих запросов нет
FAULT_MODES = ("500", "empty", "slow")
CLIENT_FAULT_TTL = timedelta(minutes=10)  # сбой, включённый на экране, сам выключается
CLIENT_SLOW_S = 8.0  # «долго»: дольше, чем помощник ждёт чтение (5 секунд), — он честно скажет «банк не ответил»
OTP_ATTEMPTS = 3


class ApiError(Exception):
    """Отказ банка: статус HTTP и текст. `code` — код ошибки в формате точки остатка."""

    def __init__(self, status: int, message: str, code: str = "") -> None:
        super().__init__(message)
        self.status, self.message, self.code = status, message, code


def attr(doc: dict[str, Any], name: str) -> str | None:
    for item in doc["attributes"]:
        if item["enumName"] == name:
            return item["value"]
    return None


def put(doc: dict[str, Any], name: str, value: str | None) -> None:
    for item in doc["attributes"]:
        if item["enumName"] == name:
            item["value"] = value
            return
    doc["attributes"].append({"enumName": name, "value": value})


def money(text: Any) -> Decimal | None:
    """Сумма из строки «5000.00»: больше нуля проверяет вызывающий; не число — None."""
    if not isinstance(text, str) or not MONEY_RE.fullmatch(text.strip().lstrip("-")):
        return None
    try:
        return Decimal(text.strip())
    except InvalidOperation:
        return None


def doc_date(doc: dict[str, Any]) -> date | None:
    raw = attr(doc, A_DATE) or ""
    if not DOC_DATE_RE.fullmatch(raw):
        return None
    try:
        return datetime.strptime(raw, "%d.%m.%Y").date()  # noqa: DTZ007 — дата без времени
    except ValueError:
        return None


def digest(doc: dict[str, Any]) -> str:
    """Отпечаток реквизитов, которые подписывает человек: код подписи годится только для них."""
    signed = {name: attr(doc, name) for name in EDITABLE}
    return hashlib.sha256(json.dumps(signed, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class TzBank:
    def __init__(self, data_dir: Path, clock: Clock, *, processing_delay_ms: int = 1500, otp_ttl_s: int = 300,
                 fraud_pause_s: int = 60, ids: TzBank | None = None, seed: TzBank | None = None) -> None:  # fmt: skip
        self.ids = ids  # копия данных посетителя: номера документов выдаёт главный банк, у двух копий они не совпадают
        self.data_dir = data_dir
        self.clock = clock
        self.fraud_pause = timedelta(seconds=max(0, fraud_pause_s))
        self.delay = timedelta(milliseconds=max(0, processing_delay_ms))
        self.otp_ttl = timedelta(seconds=otp_ttl_s)
        self.requests: deque[dict[str, Any]] = deque(maxlen=500)  # что спросили у банка: для журнала и пульта
        self.faults: dict[str, dict[str, Any]] = {}
        if seed is None:
            self.load()
        else:
            # Статические справочники только читаются. Остатки и списки документов свои;
            # исходный документ копируется перед первым доступом к изменяемой записи.
            self.clients, self.directory, self.links = seed.clients, seed.directory, seed.links
            self.balances = seed.balances.copy()
            self.documents = {cid: list(rows) for cid, rows in seed.documents.items()}
            self.strict_iban, self.user_id, self.next_id = seed.strict_iban, seed.user_id, seed.next_id
            self._runtime()
            self._shared_until = seed.next_id

    # --- данные -------------------------------------------------------------------------------------------------
    def _read(self, name: str) -> Any:
        path = self.data_dir / name
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"Данные банка из ТЗ не читаются: {path.name}") from exc

    def load(self, data_dir: Path | None = None) -> None:
        """Прочитать файлы набора заново: всё созданное в показе пропадает. Можно назвать другой набор."""
        if data_dir is not None:
            self.data_dir = data_dir
        self.__dict__.pop("ext_state", None)  # свои заявки (apps/mockbank_tz/ext.py) — тоже с чистого листа
        self.clients: dict[int, dict[str, Any]] = {int(c["id"]): c for c in self._read("clients.json")}
        self.balances: dict[tuple[int, str], Decimal] = {}
        for row in self._read("balances.json"):
            value = money(str(row["balance"]))
            if value is not None:
                self.balances[(int(row["clientId"]), str(row["accountNumber"]))] = value
        self.directory: list[dict[str, Any]] = list(self._read("counterparties.json"))
        self.links: dict[int, list[str]] = {}
        for row in self._read("client_counterparties.json"):
            self.links.setdefault(int(row["clientId"]), []).append(str(row["counterparty_id"]))
        self.documents: dict[int, list[dict[str, Any]]] = {cid: [] for cid in self.clients}
        for path in sorted(self.data_dir.glob("documents_*.json")):
            cid = int(path.stem.split("_", 1)[1])
            self.documents.setdefault(cid, []).extend(self._read(path.name))
        # Контрольные разряды счёта проверяются, если сам набор данных их соблюдает (свой набор — да; в черновом наборе
        # организаторов двенадцать счетов с неверными разрядами, там проверяется только вид счёта).
        every = [a for c in self.clients.values() for a in c.get("accounts") or []]
        every += [str(r["account"]) for r in self.directory]
        self.strict_iban = bool(every) and all(iban_checksum_ok(a) for a in every)
        known = [int(d["id"]) for docs in self.documents.values() for d in docs]
        self.next_id = max(known, default=20095190) + 1
        creators = [int(d["customerCreatorId"]) for docs in self.documents.values() for d in docs]
        # пользователь, от имени которого созданы документы в данных: он же создаёт и подписывает новые
        self.user_id = max(set(creators), key=creators.count) if creators else 30700047
        self._runtime()

    def _runtime(self) -> None:
        self._shared_until = 0
        self._detached: set[int] = set()
        self.created: dict[tuple[int, str], tuple[str, int]] = {}  # (клиент, ключ) → (тело, документ)
        self.signed: dict[tuple[int, str], tuple[int, str]] = {}  # (клиент, ключ) → (документ, тело)
        self.accepted_at: dict[int, datetime] = {}
        self.codes: dict[int, dict[str, Any]] = {}
        self.holds: dict[int, dict[str, Any]] = {}  # документ → пауза «похоже на обман»
        self.own_faults: dict[int, dict[str, dict[str, Any]]] = {}  # клиент → точка → сбой, включённый на экране
        self.phone: dict[int, list[dict[str, Any]]] = {}
        self.faults.clear()
        self.requests.clear()

    def now(self) -> datetime:
        return self.clock.now().astimezone(MINSK)

    def stamp(self) -> str:
        return self.now().strftime("%d.%m.%Y %H:%M:%S")

    # --- клиент, остаток, контрагенты -----------------------------------------------------------------------------
    def client(self, client_id: int) -> dict[str, Any]:
        found = self.clients.get(client_id)
        if found is None:
            raise ApiError(404, f"Клиент с id={client_id} не найден")
        return found

    def client_list(self) -> list[dict[str, Any]]:
        return [
            {"id": cid, "name": c.get("name", ""), "type": (c.get("type") or {}).get("nameShort"),
             "accounts": len(c.get("accounts") or []), "documents": len(self.documents.get(cid, []))}
            for cid, c in self.clients.items()
        ]  # fmt: skip

    def owners(self, account: str) -> set[int]:
        listed = {cid for cid, c in self.clients.items() if account in (c.get("accounts") or [])}
        return listed | {cid for cid, acc in self.balances if acc == account}

    def balance(self, client_id: int, account: str) -> dict[str, Any]:
        if not IBAN_RE.fullmatch(account):
            raise ApiError(400, f"Некорректный формат IBAN: {account}", "INVALID_ACCOUNT_FORMAT")
        self.tick()  # принятые платежи проводятся при любом чтении: остаток — тоже чтение
        value = self.balances.get((client_id, account))
        if value is None:
            if self.owners(account) - {client_id}:
                raise ApiError(403, f"Счет {account} принадлежит другому клиенту", "ACCESS_DENIED")
            raise ApiError(404, f"Счет {account} не найден", "ACCOUNT_NOT_FOUND")
        return {"accountNumber": account, "clientId": client_id, "currency": {"code": "933", "alphaCode": "BYN"},
                "balance": f"{value:.2f}"}  # fmt: skip

    def counterparties(self, client_id: int, unp: str | None, name: str | None) -> list[dict[str, Any]]:
        self.client(client_id)
        ids = self.links.get(client_id, [])
        word = (name or "").strip().lower()
        rows = [r for r in self.directory if r.get("counterparty_id") in ids]
        if unp:
            rows = [r for r in rows if str(r.get("unp")) == unp]
        if word:
            rows = [r for r in rows if word in str(r.get("name", "")).lower()]
        return copy.deepcopy(rows)

    # --- документы ------------------------------------------------------------------------------------------------
    def tick(self) -> None:
        """Принятые документы, которым пришло время, исполняются (или отклоняются, если денег на счёте нет)."""
        now = self.now()
        for doc_id, at in list(self.accepted_at.items()):
            if now - at < self.delay:
                continue
            del self.accepted_at[doc_id]
            cid, doc = self._find(doc_id)
            if doc is None or doc["status"]["id"] != ACCEPTED:
                continue
            key = (cid, attr(doc, A_ACCOUNT) or "")
            amount = money(attr(doc, A_AMOUNT)) or Decimal("0")
            have = self.balances.get(key)
            if have is None:
                self._status(doc, REJECTED, "Счёт списания не найден в АБС")
            elif have < amount:
                self._status(doc, REJECTED, "Недостаточно средств на счёте списания")
            else:
                self.balances[key] = have - amount
                put(doc, A_EXECUTED, self.stamp())
                put(doc, A_REFERENCE, f"IFT{int(doc['id']):013d}")
                self._status(doc, EXECUTED)

    def _find(self, doc_id: int) -> tuple[int, dict[str, Any] | None]:
        for cid, docs in self.documents.items():
            for doc in docs:
                if int(doc["id"]) == doc_id:
                    return cid, doc
        return 0, None

    @staticmethod
    def _status(doc: dict[str, Any], code: int, note: str | None = None) -> None:
        doc["status"] = {**STATUSES[code], "businessDescription": note}
        doc["status"] = {k: doc["status"][k] for k in ("id", "name", "businessDescription", "iconName", "statusColor")}

    def list_documents(self, client_id: int, *, doc_type: str | None, status_id: int | None, date_from: date | None,
                       date_to: date | None, favorite: bool | None, limit: int,
                       offset: int) -> list[dict[str, Any]]:  # fmt: skip
        self.client(client_id)
        self.tick()
        rows = self.documents.get(client_id, [])
        if doc_type:
            rows = [d for d in rows if d.get("docType") == doc_type]
        if status_id is not None:
            rows = [d for d in rows if d["status"]["id"] == status_id]
        if favorite is not None:
            rows = [d for d in rows if bool(d.get("isFavorite")) is favorite]
        if date_from or date_to:
            dated = [(doc_date(d), d) for d in rows]
            rows = [
                d for day, d in dated if day and (not date_from or day >= date_from) and (not date_to or day <= date_to)
            ]
        return rows[offset : offset + limit]  # JSONResponse немедленно сериализует срез

    def own(self, client_id: int, doc_id: int) -> dict[str, Any]:
        self.client(client_id)
        self.tick()
        for index, doc in enumerate(self.documents.get(client_id, [])):
            if int(doc["id"]) == doc_id:
                if doc_id < self._shared_until and doc_id not in self._detached:
                    doc = self.documents[client_id][index] = copy.deepcopy(doc)
                    self._detached.add(doc_id)
                return doc
        raise ApiError(404, f"Документ id={doc_id} не найден")

    def create(self, client_id: int, user_id: int, body: dict[str, Any], key: str) -> int:
        client = self.client(client_id)
        if body.get("docType") not in DOC_TYPES or body.get("serviceType") not in SERVICE_TYPES:
            raise ApiError(400, "Неверное значение docType или serviceType")
        creator = body.get("customerCreatorId")
        if not isinstance(creator, int) or isinstance(creator, bool):
            raise ApiError(400, "Поле customerCreatorId обязательно и должно быть числом")
        if creator != user_id:
            raise ApiError(403, f"У пользователя customerCreatorId={creator} отсутствуют полномочия на создание "
                                f"документов {body['docType']}")  # fmt: skip
        same = json.dumps(body, sort_keys=True, ensure_ascii=False)
        before = self.created.get((client_id, key))
        if before is not None:
            if before[0] != same:
                raise ApiError(409, "Повторный запрос с тем же X-Idempotency-Key, но с другими параметрами")
            return before[1]
        counter = self.ids or self
        doc_id, counter.next_id = counter.next_id, counter.next_id + 1
        mine = self.documents.setdefault(client_id, [])
        post = next((d.get("postClientCreatorId") for d in mine if d.get("postClientCreatorId")), client_id)
        doc: dict[str, Any] = {"id": doc_id, "attributes": [], "docType": body["docType"], "status": {},
                               "customerCreatorId": creator, "postClientCreatorId": post,
                               "serviceType": body["serviceType"], "isFavorite": False}  # fmt: skip
        put(doc, A_UNP, client.get("unp"))
        put(doc, A_DATE, self.now().strftime("%d.%m.%Y"))
        self._readiness(doc)
        mine.append(doc)
        self.created[(client_id, key)] = (same, doc_id)
        return doc_id

    def _readiness(self, doc: dict[str, Any]) -> None:
        missing = [title for name, title in REQUIRED if not attr(doc, name)]
        if missing:
            self._status(doc, DRAFT, "Не заполнены обязательные реквизиты: " + ", ".join(missing))
        else:
            self._status(doc, READY)

    def fill(self, client_id: int, doc_id: int, body: dict[str, Any]) -> dict[str, Any]:
        doc = self.own(client_id, doc_id)
        favorite = body.get("isFavorite")
        if favorite is not None and not isinstance(favorite, bool):
            raise ApiError(400, "Поле isFavorite должно быть true или false")
        items = body.get("attributes")
        if not isinstance(items, list) or not all(
            isinstance(x, dict) and "enumName" in x and "value" in x for x in items
        ):
            raise ApiError(400, "Поле attributes обязательно: массив объектов {enumName, value}")
        names = [str(x["enumName"]) for x in items]
        if len(set(names)) != len(names):
            raise ApiError(400, "Дублирование одинаковых enumName в одном запросе")
        for name in names:
            if name in READ_ONLY:
                raise ApiError(400, f"Реквизит {name} системный, изменить его нельзя")
            if name not in EDITABLE:
                raise ApiError(400, f"Неизвестный реквизит {name}")
        if items and doc["status"]["id"] not in (DRAFT, READY):
            status = doc["status"]
            raise ApiError(409, f"Редактирование запрещено: документ id={doc_id} находится в статусе "
                                f"'{status['name']}' ({status['id']})")  # fmt: skip
        for item in items:
            value = item["value"]
            if value is not None and not isinstance(value, str):
                raise ApiError(400, f"Значение реквизита {item['enumName']} должно быть строкой или null")
            self._check(client_id, str(item["enumName"]), value)
        for item in items:
            put(doc, str(item["enumName"]), item["value"] or None)
        if favorite is not None:
            doc["isFavorite"] = favorite
        if items:
            if attr(doc, A_ACCOUNT) and not attr(doc, A_CURRENCY):
                put(doc, A_CURRENCY, "933")
            self._readiness(doc)
            self.codes.pop(doc_id, None)  # реквизиты изменили — прежний код подписи больше не годится
        return copy.deepcopy(doc)

    def _check(self, client_id: int, name: str, value: str | None) -> None:
        if not value:
            return
        if name == A_AMOUNT:
            amount = money(value)
            if amount is None:
                raise ApiError(422, "Сумма платежа: нужно число с разделителем «.» и не более чем двумя знаками")
            if amount <= 0:
                raise ApiError(422, "Сумма платежа должна быть больше нуля")
        elif name in (A_ACCOUNT, A_PAYEE_ACCOUNT):
            if not IBAN_RE.fullmatch(value):
                raise ApiError(422, f"Неверный формат IBAN: {value}")
            if self.strict_iban and not iban_checksum_ok(value):
                raise ApiError(422, f"Неверные контрольные разряды счёта {value}: проверьте номер счёта")
            if name == A_ACCOUNT and client_id not in self.owners(value):
                raise ApiError(422, f"Счёт списания {value} не принадлежит клиенту")
        elif name == A_PAYEE_BIC and not BIC_RE.fullmatch(value):
            raise ApiError(422, f"Неверный формат БИК: {value}")
        elif name == A_DATE and (
            not DOC_DATE_RE.fullmatch(value) or doc_date({"attributes": [{"enumName": A_DATE, "value": value}]}) is None
        ):
            raise ApiError(422, "Дата документа: нужен формат ДД.ММ.ГГГГ")
        elif name == A_PURPOSE and len(value) > 210:
            raise ApiError(422, "Назначение платежа длиннее 210 знаков")

    # --- пауза «похоже на обман» -------------------------------------------------------------------------------------
    def hold(self, client_id: int, doc_id: int, signals: list[str]) -> dict[str, Any]:
        """Приостановить документ: до конца паузы банк не выдаёт код и не принимает подпись. В описании API такой
        точки нет — это внутреннее дело банка. Паузу можно только поставить и дополнить; снять её запросом нельзя."""
        doc = self.own(client_id, doc_id)
        if doc["status"]["id"] not in (DRAFT, READY):
            raise ApiError(409, f"Документ id={doc_id} уже не ждёт подписи: статус '{doc['status']['name']}'")
        hold = self.holds.get(doc_id)
        if hold is None:
            hold = self.holds[doc_id] = {"signals": [], "setAt": self.now(), "releaseAt": self.now() + self.fraud_pause}
            self.codes.pop(doc_id, None)  # код, выданный до паузы, больше не действует
        hold["signals"] = sorted({*hold["signals"], *(str(s) for s in signals)})
        left = max(0, int((hold["releaseAt"] - self.now()).total_seconds()))
        return {"documentId": doc_id, "signals": hold["signals"], "setAt": hold["setAt"].isoformat(),
                "releaseAt": hold["releaseAt"].isoformat(), "pauseSeconds": int(self.fraud_pause.total_seconds()),
                "secondsLeft": left}  # fmt: skip

    def _held(self, doc_id: int) -> None:
        hold = self.holds.get(doc_id)
        if hold is None or self.now() >= hold["releaseAt"]:
            return
        left = int((hold["releaseAt"] - self.now()).total_seconds()) + 1
        raise ApiError(409, f"Документ id={doc_id} приостановлен банком: похоже на обман. Подписать можно через "
                            f"{left} с. Положите трубку и позвоните в банк сами.")  # fmt: skip

    # --- код подписи и подпись --------------------------------------------------------------------------------------
    def send_code(self, client_id: int, doc_id: int) -> dict[str, Any]:
        """Одноразовый код на «телефон» клиента. В описании API такой точки нет: это внутреннее дело банка."""
        doc = self.own(client_id, doc_id)
        self._held(doc_id)
        if doc["status"]["id"] != READY:
            raise ApiError(409, f"Документ id={doc_id} не готов к подписанию: статус '{doc['status']['name']}'")
        code = f"{secrets.randbelow(10**6):06d}"
        expires = self.now() + self.otp_ttl
        challenge = str(uuid.uuid4())
        self.codes[doc_id] = {"challenge": challenge, "code": code, "expires": expires, "left": OTP_ATTEMPTS,
                              "digest": digest(doc)}  # fmt: skip
        amount = money(attr(doc, A_AMOUNT)) or Decimal("0")
        shown = f"{amount:,.2f}".replace(",", " ").replace(".", ",")
        text = (f"Код {code}. Платёж {shown} BYN, получатель {attr(doc, A_PAYEE)}, документ № {doc_id}. "
                "Никому не сообщайте код.")  # fmt: skip
        self.phone.setdefault(client_id, []).append(
            {"id": challenge, "receivedAt": self.now().isoformat(), "text": text, "code": code, "documentId": doc_id}
        )
        return {"challengeId": challenge, "documentId": doc_id, "expiresAt": expires.isoformat(),
                "attemptsLeft": OTP_ATTEMPTS}  # fmt: skip

    def sign(self, client_id: int, user_id: int, doc_id: int, body: dict[str, Any], key: str) -> dict[str, Any]:
        doc = self.own(client_id, doc_id)
        signer, kind, signature = body.get("signerId"), body.get("signType"), body.get("signature")
        if not isinstance(signer, int) or isinstance(signer, bool) or kind not in SIGN_TYPES:
            raise ApiError(400, "Нужны signerId (число) и signType (OTP_SMS или GOS_ECP)")
        if not isinstance(signature, str) or not signature.strip():
            raise ApiError(400, "Поле signature обязательно")
        same = json.dumps(body, sort_keys=True, ensure_ascii=False)
        before = self.signed.get((client_id, key))
        if before is not None:
            if before != (doc_id, same):
                raise ApiError(409, "Конфликт X-Idempotency-Key: ключ уже использован для другого запроса")
            return copy.deepcopy(doc)
        if signer != user_id:
            raise ApiError(403, f"У пользователя signerId={signer} нет права подписи платёжных документов")
        if doc["status"]["id"] != READY:
            status = doc["status"]
            raise ApiError(409, f"Документ id={doc_id} нельзя подписать: статус '{status['name']}' ({status['id']})")
        self._held(doc_id)
        if kind != "OTP_SMS":
            raise ApiError(422, "Ошибка проверки ЭЦП: в прототипе проверяется только одноразовый код (OTP_SMS)")
        sent = self.codes.get(doc_id)
        if sent is None:
            raise ApiError(422, "Код подтверждения не запрашивался или уже использован")
        if self.now() > sent["expires"]:
            del self.codes[doc_id]
            raise ApiError(422, "Срок действия кода подтверждения истёк")
        if sent["digest"] != digest(doc):
            del self.codes[doc_id]
            raise ApiError(422, "Документ изменён после выдачи кода подтверждения")
        if not hmac.compare_digest(str(sent["code"]), signature.strip()):
            sent["left"] -= 1
            if sent["left"] <= 0:
                del self.codes[doc_id]
                raise ApiError(422, "Неверный код подтверждения: попытки исчерпаны")
            raise ApiError(422, f"Неверный код подтверждения, осталось попыток: {sent['left']}")
        del self.codes[doc_id]
        put(doc, A_RECEIVED, self.stamp())
        self._status(doc, ACCEPTED)
        self.accepted_at[doc_id] = self.now()
        self.signed[(client_id, key)] = (doc_id, same)
        return copy.deepcopy(doc)

    # --- сбои для показа --------------------------------------------------------------------------------------------
    def set_fault(self, endpoint: str, mode: str | None, *, count: int | None = None, seconds: float = 8.0) -> None:
        if endpoint not in ENDPOINTS:
            raise ApiError(400, f"Нет такой точки: {endpoint}")
        if mode in (None, "", "off"):
            self.faults.pop(endpoint, None)
            return
        if mode not in FAULT_MODES:
            raise ApiError(400, f"Нет такого сбоя: {mode}")
        self._can_fail(endpoint, mode)
        self.faults[endpoint] = {"mode": mode, "left": count, "seconds": seconds}

    @staticmethod
    def _can_fail(endpoint: str, mode: str | None) -> None:
        if endpoint in WRITES and mode == "empty":
            raise ApiError(400, "Пустого ответа у этого запроса не бывает: выберите «500» или «долго»")

    # Сбои, которые человек включил сам на экране приложения: действуют только на запросы его клиента и сами
    # выключаются через `CLIENT_FAULT_TTL` — на сайте клиент общий, забытый сбой не должен мешать следующему.
    def client_faults(self, client_id: int) -> dict[str, dict[str, Any]]:
        mine = self.own_faults.get(client_id, {})
        for endpoint in [e for e, f in mine.items() if self.now() >= f["until"]]:
            del mine[endpoint]
        return {
            e: {"mode": f["mode"], "seconds": f["seconds"], "until": f["until"].isoformat()} for e, f in mine.items()
        }

    def set_client_fault(self, client_id: int, endpoint: str, mode: str | None) -> None:
        if endpoint not in ENDPOINTS:
            raise ApiError(400, f"Нет такой точки: {endpoint}")
        mine = self.own_faults.setdefault(client_id, {})
        if mode in (None, "", "off"):
            mine.pop(endpoint, None)
            return
        if mode not in FAULT_MODES:
            raise ApiError(400, f"Нет такого сбоя: {mode}")
        self._can_fail(endpoint, mode)
        mine[endpoint] = {"mode": mode, "left": None, "seconds": CLIENT_SLOW_S, "until": self.now() + CLIENT_FAULT_TTL}

    def take_fault(self, endpoint: str, client_id: int | None = None) -> dict[str, Any] | None:
        """Сбой для этого запроса, если он включён: свой у клиента или общий. Сбой «на N запросов» сам выключается."""
        if client_id is not None and endpoint in self.client_faults(client_id):
            return dict(self.own_faults[client_id][endpoint])
        found = self.faults.get(endpoint)
        if found is None:
            return None
        if found["left"] is not None:
            found["left"] -= 1
            if found["left"] <= 0:
                del self.faults[endpoint]
        return dict(found)
