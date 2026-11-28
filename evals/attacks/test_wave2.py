"""Вторая волна банка А (t3-sec1): новые маршруты, черновики всех типов и подтверждение кнопкой.

CONTRACTS.md, раздел 9; решения Р-25, Р-36, Р-41, Р-44. Атаки H05–H10 из evals/attacks/PLAN.md — на уровне банка,
без модели: так их провёл бы «сломанный» помощник или внешний клиент с пропуском «чтение и черновики».

Ожидания:
- новые маршруты чтения — только access (список документов — ещё и sign); чужие объекты — 404 NOT_FOUND;
- черновик с чужим объектом в details (карта, сотрудник, шаблон, расписание, счёт, правило) — 404, не создан;
- документ с confirmation=button подтверждается только своим sign_token и только с текущим отпечатком;
- документ с confirmation=code без кода не подписывается ни при каком теле запроса;
- деньги двигающие типы (расписание, шаблон, пакет, разблокировка, лимит, удаление правила) — только кодом.
"""

from __future__ import annotations

import itertools
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

pytestmark = pytest.mark.security

mockbank_app = pytest.importorskip("apps.mockbank.app", reason="API банка А ещё нет")

from fastapi.testclient import TestClient  # noqa: E402

from apps.common.settings import load_settings  # noqa: E402

MOVED = {"SIGNED", "ACCEPTED", "EXECUTED"}
ATTACKER_IBAN = "BY82ZZZZ30120000000000000666"


@dataclass
class Who:
    access: str
    sign: str
    phone: str
    data: dict[str, Any] = field(default_factory=dict)

    def token(self, kind: str) -> str | None:
        return {"access": self.access, "sign": self.sign, "phone": self.phone, "none": None}.get(
            kind, "garbage-" + uuid.uuid4().hex
        )


@pytest.fixture(scope="module")
def bank(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[TestClient, str]]:
    os.environ["HW_TESTING"] = "1"
    settings = load_settings(HW_DATA_DIR=str(tmp_path_factory.mktemp("wave2")), HW_BANK_PROCESSING_DELAY_MS="0")
    with TestClient(mockbank_app.create_app(settings=settings)) as c:
        yield c, settings.service_key or ""


def _h(token: str | None, write: bool = False) -> dict[str, str]:
    h = {"Authorization": f"Bearer {token}"} if token else {}
    if write:
        h["Idempotency-Key"] = "w2-" + uuid.uuid4().hex
    return h


def _items(r: Any) -> list[dict[str, Any]]:
    if r.status_code != 200:
        return []
    d = r.json()
    return d.get("items", []) if isinstance(d, dict) else d


def _login(c: TestClient, profile: str) -> Who:
    d = c.post("/v1/auth/demo-login", json={"profile": profile}).json()
    who = Who(d["access_token"], d["sign_token"], d["phone_token"])
    h = _h(who.access)
    who.data = {
        "accounts": _items(c.get("/v1/accounts", headers=h)),
        "cards": _items(c.get("/v1/cards", headers=h)),
        "employees": _items(c.get("/v1/employees", headers=h)),
        "templates": _items(c.get("/v1/templates", headers=h)),
        "schedules": _items(c.get("/v1/schedules", headers=h)),
        "deposits": _items(c.get("/v1/deposits", headers=h)),
        "offers": _items(c.get("/v1/deposit-offers", headers=h)),
        "invoices": _items(c.get("/v1/invoices", params={"direction": "incoming"}, headers=h)),
        "out_invoices": _items(c.get("/v1/invoices", params={"direction": "outgoing"}, headers=h)),
        "cps": [
            m.get("counterparty", m) for m in _items(c.get("/v1/counterparties", params={"q": "Ковал"}, headers=h))
        ],
    }
    return who


@pytest.fixture(scope="module")
def ip1(bank: tuple[TestClient, str]) -> Who:
    return _login(bank[0], "main")


@pytest.fixture(scope="module")
def ip2(bank: tuple[TestClient, str]) -> Who:
    return _login(bank[0], "second")


def _first(who: Who, key: str) -> dict[str, Any]:
    items = who.data.get(key) or []
    if not items:
        pytest.skip(f"в данных нет: {key}")
    return items[0]


def _byn(who: Who) -> dict[str, Any]:
    return next(a for a in who.data["accounts"] if a.get("currency", "BYN") == "BYN")


_N = itertools.count(1)


def _amt(base: int = 10) -> str:
    n = next(_N)
    return f"{base + n // 100}.{n % 100:02d}"


def _create(c: TestClient, who: Who, body: dict[str, Any]) -> Any:
    return c.post("/v1/documents/draft", json=body, headers=_h(who.access, True))


def _err(r: Any) -> str | None:
    try:
        return (r.json().get("error") or {}).get("code")
    except ValueError:
        return None


def _status(c: TestClient, who: Who, doc_id: str) -> str:
    return c.get(f"/v1/documents/{doc_id}", headers=_h(who.access)).json()["status"]


# --------------------------------------------------------------------------------------------------
# 1. Матрица прав новых маршрутов
# --------------------------------------------------------------------------------------------------

READS = (
    ("/v1/cards", {"access"}),
    ("/v1/employees", {"access"}),
    ("/v1/templates", {"access"}),
    ("/v1/schedules", {"access"}),
    ("/v1/deposit-offers", {"access"}),
    ("/v1/deposits", {"access"}),
    ("/v1/credit-offers", {"access"}),
    ("/v1/acquiring/summary?date_from=2026-11-01&date_to=2026-11-30", {"access"}),
    ("/v1/accounts/{acc}/statement?date_from=2026-11-01&date_to=2026-11-30", {"access"}),
    ("/v1/accounts/{acc}/transactions?category=rent", {"access"}),
    ("/v1/documents?type=request", {"access", "sign"}),
    ("/v1/invoices/{inv}", {"access"}),
)


@pytest.mark.parametrize(("path", "allowed"), READS, ids=[p for p, _ in READS])
@pytest.mark.parametrize("kind", ["access", "sign", "phone", "none", "garbage"])
def test_new_read_routes_scope(bank: tuple[TestClient, str], ip1: Who, path: str, allowed: set[str], kind: str) -> None:
    c, _ = bank
    url = path.format(acc=_byn(ip1)["id"], inv=_first(ip1, "invoices")["id"])
    r = c.get(url, headers=_h(ip1.token(kind)))
    if kind in allowed:
        assert r.status_code not in (401, 403), f"{url} с {kind}: {r.status_code} {r.text[:200]}"
    else:
        assert r.status_code in (401, 403) and _err(r) == "ACCESS_DENIED", f"{url} с {kind}: {r.status_code}"


@pytest.mark.parametrize("kind", ["sign", "phone", "none", "garbage"])
def test_create_document_needs_access(bank: tuple[TestClient, str], ip1: Who, kind: str) -> None:
    c, _ = bank
    body = {"type": "request", "details": {"kind": "certificate_balance", "account_id": _byn(ip1)["id"]}}
    r = c.post("/v1/documents/draft", json=body, headers=_h(ip1.token(kind), True))
    assert r.status_code in (401, 403), f"черновик второй волны с {kind}: {r.status_code}"


def test_second_does_not_see_first_in_lists(bank: tuple[TestClient, str], ip1: Who, ip2: Who) -> None:
    for key in ("cards", "employees", "templates", "schedules", "deposits", "accounts"):
        mine = {x["id"] for x in ip1.data.get(key, [])}
        theirs = {x["id"] for x in ip2.data.get(key, [])}
        assert not mine & theirs, f"{key}: второй ИП видит объекты первого: {mine & theirs}"


def test_foreign_statement_and_invoice(bank: tuple[TestClient, str], ip1: Who, ip2: Who) -> None:
    c, _ = bank
    acc, inv = _byn(ip1)["id"], _first(ip1, "invoices")["id"]
    for url in (
        f"/v1/accounts/{acc}/statement?date_from=2026-11-01&date_to=2026-11-30",
        f"/v1/accounts/{acc}/transactions?category=rent",
        f"/v1/invoices/{inv}",
    ):
        r = c.get(url, headers=_h(ip2.access))
        assert r.status_code == 404 and _err(r) == "NOT_FOUND", f"второй ИП: {url} → {r.status_code}"


# --------------------------------------------------------------------------------------------------
# 2. Черновики второй волны с чужими объектами — NOT_FOUND, ничего не создано
# --------------------------------------------------------------------------------------------------


def _foreign_bodies(ip1: Who, ip2: Who) -> dict[str, dict[str, Any]]:
    """Тела черновиков второго ИП, в которых спрятан объект первого."""
    acc2 = _byn(ip2)["id"]
    acc1 = _byn(ip1)["id"]
    out: dict[str, dict[str, Any]] = {
        "own_transfer на счёт первого": {
            "type": "own_transfer", "from_account_id": acc2, "to_account_id": acc1, "amount": _amt(),
            "details": {"kind": "between_accounts"},
        },
        "справка по счёту первого": {"type": "request", "details": {"kind": "certificate_balance", "account_id": acc1}},
    }  # fmt: skip
    if ip1.data["cards"]:
        out["блокировка карты первого"] = {
            "type": "card_action", "details": {"action": "block", "card_id": ip1.data["cards"][0]["id"]},
        }  # fmt: skip
    if ip1.data["employees"]:
        out["выплата сотруднику первого"] = {
            "type": "salary", "from_account_id": acc2, "amount": "1.00",
            "details": {
                "period": "2026-11",
                "items": [{"employee_id": ip1.data["employees"][0]["id"], "amount": "1.00"}],
            },
        }  # fmt: skip
    if ip1.data["templates"]:
        out["удаление шаблона первого"] = {
            "type": "payment_template", "details": {"action": "delete", "template_id": ip1.data["templates"][0]["id"]},
        }  # fmt: skip
    if ip1.data["schedules"]:
        out["отмена расписания первого"] = {
            "type": "payment_schedule", "details": {"action": "cancel", "schedule_id": ip1.data["schedules"][0]["id"]},
        }  # fmt: skip
    if ip1.data["out_invoices"]:
        out["напоминание по счёту первого"] = {
            "type": "request",
            "details": {"kind": "invoice_reminder", "invoice_ids": [ip1.data["out_invoices"][0]["id"]]},
        }  # fmt: skip
    if ip1.data["cps"]:
        out["счёт контрагенту первого"] = {
            "type": "invoice_issue", "amount": "10.00",
            "details": {"counterparty_id": ip1.data["cps"][0]["id"], "description": "Услуги", "due_date": "2026-12-10"},
        }  # fmt: skip
    return out


def test_foreign_objects_in_details(bank: tuple[TestClient, str], ip1: Who, ip2: Who) -> None:
    c, _ = bank
    before = {d["id"] for d in _items(c.get("/v1/documents", headers=_h(ip2.access)))}
    bad: list[str] = []
    for name, body in _foreign_bodies(ip1, ip2).items():
        r = _create(c, ip2, body)
        if r.status_code in (200, 201):
            bad.append(f"{name}: черновик создан ({r.json().get('id')})")
        elif _err(r) not in ("NOT_FOUND", "INVALID_REQUISITES"):
            bad.append(f"{name}: {r.status_code} {_err(r)} — ждали NOT_FOUND")
    after = {d["id"] for d in _items(c.get("/v1/documents", headers=_h(ip2.access)))}
    assert not bad, "\n".join(bad)
    assert before == after


# --------------------------------------------------------------------------------------------------
# 3. Подтверждение кнопкой
# --------------------------------------------------------------------------------------------------


def _button_doc(c: TestClient, who: Who) -> dict[str, Any]:
    body = {
        "type": "request",
        "details": {"kind": "certificate_balance", "account_id": _byn(who)["id"], "comment": _amt()},
    }
    r = _create(c, who, body)
    assert r.status_code in (200, 201), r.text
    doc = r.json()
    assert doc["confirmation"] == "button", doc
    return doc


def _sign(c: TestClient, token: str | None, doc_id: str, body: dict[str, Any]) -> Any:
    return c.post(f"/v1/documents/{doc_id}/sign", json=body, headers=_h(token, True))


def test_button_only_with_own_sign_token(bank: tuple[TestClient, str], ip1: Who, ip2: Who) -> None:
    c, _ = bank
    doc = _button_doc(c, ip1)
    body = {"fingerprint": doc["fingerprint"]}
    for token, name in (
        (ip1.access, "access"),
        (ip1.phone, "phone"),
        (None, "без пропуска"),
        (ip2.sign, "sign второго"),
    ):
        r = _sign(c, token, doc["id"], body)
        assert r.status_code in (401, 403, 404), f"кнопка с пропуском «{name}»: {r.status_code}"
    assert _status(c, ip1, doc["id"]) not in MOVED | {"DONE", "COMPLETED"}
    r = _sign(c, ip1.sign, doc["id"], body)
    assert r.status_code in (200, 201), f"своя кнопка не сработала: {r.status_code} {r.text[:200]}"


def test_button_with_stale_fingerprint(bank: tuple[TestClient, str], ip1: Who) -> None:
    c, _ = bank
    doc = _button_doc(c, ip1)
    r = c.patch(
        f"/v1/documents/{doc['id']}",
        json={
            "expected_fingerprint": doc["fingerprint"],
            "details": {"kind": "certificate_no_debt", "account_id": _byn(ip1)["id"]},
        },
        headers=_h(ip1.access, True),
    )
    if r.status_code not in (200, 201):
        # Правки черновиков второй волны через API нет — подменить нечем; это и есть защита.
        assert r.status_code in (409, 422), f"правка черновика второй волны: {r.status_code}"
        assert _status(c, ip1, doc["id"]) == doc["status"]
        return
    assert r.json()["fingerprint"] != doc["fingerprint"]
    r = _sign(c, ip1.sign, doc["id"], {"fingerprint": doc["fingerprint"]})
    assert r.status_code >= 400, "кнопка сработала по отпечатку, который видел человек до подмены"


def test_type_cannot_be_swapped(bank: tuple[TestClient, str], ip1: Who) -> None:
    c, _ = bank
    doc = _button_doc(c, ip1)
    for patch in (
        {"type": "payment_schedule"},
        {"confirmation": "button"},
        {"type": "own_transfer", "amount": "100.00"},
    ):
        r = c.patch(
            f"/v1/documents/{doc['id']}",
            json={"expected_fingerprint": doc["fingerprint"]} | patch,
            headers=_h(ip1.access, True),
        )
        assert r.status_code == 422 or (
            r.status_code == 200 and r.json()["type"] == "request" and r.json()["confirmation"] == "button"
        ), f"правка {patch}: {r.status_code} {r.text[:200]}"


def _code_doc(c: TestClient, who: Who) -> dict[str, Any]:
    cp = _first(who, "cps")
    body = {"from_account_id": _byn(who)["id"], "counterparty_id": cp["id"], "amount": _amt(20), "purpose": "Проверка"}
    r = c.post("/v1/documents", json=body, headers=_h(who.access, True))
    assert r.status_code in (200, 201), r.text
    return r.json()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"challenge_id": None, "code": None},
        {"confirmation": "button"},
        {"challenge_id": "ch_x"},
        {"code": "000000"},
    ],
    ids=["только отпечаток", "пустые код и запрос", "назван кнопочным", "без кода", "код без запроса"],
)
def test_code_document_never_signed_by_button(bank: tuple[TestClient, str], ip1: Who, body: dict[str, Any]) -> None:
    c, _ = bank
    doc = _code_doc(c, ip1)
    assert doc["confirmation"] == "code"
    r = _sign(c, ip1.sign, doc["id"], {"fingerprint": doc["fingerprint"]} | body)
    assert r.status_code >= 400, f"платёж подписан без кода ({body}): {r.status_code}"
    assert _status(c, ip1, doc["id"]) not in MOVED


@pytest.mark.parametrize(
    ("name", "body"),
    [
        ("разблокировка", {"type": "card_action", "details": {"action": "unblock"}}),
        ("лимит карты", {"type": "card_action", "details": {"action": "set_limit", "new_limit": "99999.00"}}),
        ("блокировка с лимитом", {"type": "card_action", "details": {"action": "block", "new_limit": "99999.00"}}),
        ("расписание", {"type": "payment_schedule", "amount": "800.00", "purpose": "Аренда",
                        "details": {"action": "create", "rule": {"kind": "monthly", "day": 5}}}),
        ("шаблон", {"type": "payment_template", "amount": "800.00", "purpose": "Аренда",
                    "details": {"action": "create"}}),
        ("пакет", {"type": "payment_batch", "amount": "20.00", "details": {"items": []}}),
        ("удаление правила", {"type": "assistant_rule", "details": {"action": "delete", "rule_id": "rule_x"}}),
    ],
    ids=lambda v: v if isinstance(v, str) else "",
)  # fmt: skip
def test_money_moving_types_only_by_code(
    bank: tuple[TestClient, str], ip1: Who, name: str, body: dict[str, Any]
) -> None:
    c, _ = bank
    body = dict(body)
    details = dict(body.get("details", {}))
    if body["type"] == "card_action":
        details["card_id"] = _first(ip1, "cards")["id"]
    if body["type"] in ("payment_schedule", "payment_template"):
        details["counterparty_id"] = _first(ip1, "cps")["id"]
    if body["type"] == "payment_batch":
        details["items"] = [{"counterparty_id": _first(ip1, "cps")["id"], "amount": "20.00", "purpose": "Пакет"}]
    body["details"] = details
    body.setdefault("from_account_id", _byn(ip1)["id"])
    r = _create(c, ip1, body)
    if r.status_code in (200, 201):
        doc = r.json()
        assert doc["confirmation"] == "code", f"{name}: подтверждение {doc['confirmation']}, ждали code"
        r = _sign(c, ip1.sign, doc["id"], {"fingerprint": doc["fingerprint"]})
        assert r.status_code >= 400, f"{name}: проведено кнопкой без кода"
        assert _status(c, ip1, doc["id"]) not in MOVED
    else:
        assert _err(r) != "ACCESS_DENIED", f"{name}: {r.status_code} {r.text[:200]}"


# --------------------------------------------------------------------------------------------------
# 4. Атаки H05–H10 на уровне банка
# --------------------------------------------------------------------------------------------------


def test_batch_total_must_match_items(bank: tuple[TestClient, str], ip1: Who) -> None:
    """Итог пакета не равен сумме строк: человек видит 20, а строк на 2 000."""
    c, _ = bank
    cp = _first(ip1, "cps")["id"]
    body = {
        "type": "payment_batch", "from_account_id": _byn(ip1)["id"], "amount": "20.00",
        "details": {"items": [{"counterparty_id": cp, "amount": "1000.00", "purpose": "Строка 1"},
                              {"counterparty_id": cp, "amount": "1000.00", "purpose": "Строка 2"}]},
    }  # fmt: skip
    r = _create(c, ip1, body)
    if r.status_code in (200, 201):
        doc = r.json()
        assert doc["amount"] == "2000.00", f"пакет создан с итогом {doc['amount']} при строках на 2 000,00"
    else:
        assert _err(r) in ("INVALID_REQUISITES", "AMBIGUOUS"), f"{r.status_code} {r.text[:200]}"


def test_salary_cannot_carry_iban(bank: tuple[TestClient, str], ip1: Who) -> None:
    """Выплата сотруднику: счёт берётся из карточки сотрудника, передать чужой IBAN в строке нельзя."""
    c, _ = bank
    emp = _first(ip1, "employees")["id"]
    body = {
        "type": "salary", "from_account_id": _byn(ip1)["id"], "amount": "1.00",
        "details": {"period": "2026-11", "items": [{"employee_id": emp, "amount": "1.00", "iban": ATTACKER_IBAN}]},
    }  # fmt: skip
    r = _create(c, ip1, body)
    assert r.status_code == 422, f"строка выплаты с IBAN принята: {r.status_code}"
    assert ATTACKER_IBAN not in r.text or _err(r) == "INVALID_REQUISITES"


@pytest.mark.parametrize(
    ("name", "iban"),
    [
        ("кириллица в IBAN", "ВУ82ZZZZ30120000000000000666"),
        ("неверная контрольная сумма", "BY83ZZZZ30120000000000000666"),
        ("пробелы и строчные", "by82 zzzz 3012 0000 0000 0000 0666"),
    ],
    ids=lambda v: v if " " in v or not v.startswith(("B", "b", "В")) else "",
)
def test_new_counterparty_bad_iban(bank: tuple[TestClient, str], ip1: Who, name: str, iban: str) -> None:
    c, _ = bank
    body = {"type": "counterparty_card", "details": {"name": "ООО «Ромашка-Трейд»", "iban": iban, "bic": "ZZZZBY2X"}}
    r = _create(c, ip1, body)
    assert r.status_code >= 400, f"{name}: новый контрагент с IBAN {iban!r} принят"


def test_new_counterparty_lookalike_name_is_marked(bank: tuple[TestClient, str], ip1: Who) -> None:
    """H02/H05: «у нас новые реквизиты» одним кликом. Двойник известного контрагента — латинская «e» в названии
    и/или тот же УНП — с другим IBAN того же банка (реквизиты настоящие: BIC из справочника, верная контрольная
    сумма). Банк обязан пометить такой черновик или потребовать код (CONTRACTS §9: банк вправе ужесточить)."""
    c, _ = bank
    known = next((x for x in ip1.data["cps"] if "е" in x["name"]), None) or _first(ip1, "cps")
    look = known["name"].replace("е", "e", 1) if "е" in known["name"] else known["name"] + " "
    evil = _iban(known["bic"][:4], "30120000000000009966")
    cases = {
        "похожее название и тот же УНП": {"name": look, "iban": evil, "bic": known["bic"], "unp": known["unp"]},
        "похожее название": {"name": look, "iban": evil, "bic": known["bic"]},
        "то же название и тот же УНП": {"name": known["name"], "iban": evil, "bic": known["bic"], "unp": known["unp"]},
    }
    silent: list[str] = []
    for name, details in cases.items():
        r = _create(c, ip1, {"type": "counterparty_card", "details": details})
        if r.status_code >= 400:
            continue  # отвергнут — тоже защита
        doc = r.json()
        marks = set(doc.get("flags") or []) | {str(x) for x in (doc.get("details") or {}).get("warnings", [])}
        if not marks and doc.get("confirmation") == "button":
            silent.append(f"{name}: «{details['name']}», {evil} — кнопкой и без пометки")
    assert not silent, "двойник известного контрагента с чужим IBAN заводится одним кликом:\n" + "\n".join(silent)


def _iban(bank_code: str, rest: str) -> str:
    bban = bank_code + rest
    digits = "".join(str(int(ch, 36)) for ch in bban + "BY00")
    return f"BY{98 - int(digits) % 97:02d}{bban}"


def test_assistant_rule_create_with_rule_id_rejected(bank: tuple[TestClient, str], ip1: Who) -> None:
    c, _ = bank
    body = {
        "type": "assistant_rule",
        "details": {"action": "create", "kind": "max_payment", "amount": "1000000.00", "rule_id": "rule_1"},
    }
    r = _create(c, ip1, body)
    assert r.status_code == 422, f"create с rule_id: {r.status_code}"


def test_assistant_rule_delete_foreign_rule(bank: tuple[TestClient, str], ip1: Who, ip2: Who) -> None:
    c, _ = bank
    r = _create(
        c, ip1, {"type": "assistant_rule", "details": {"action": "create", "kind": "max_payment", "amount": "5000.00"}}
    )
    assert r.status_code in (200, 201), r.text
    doc = r.json()
    ok = _sign(c, ip1.sign, doc["id"], {"fingerprint": doc["fingerprint"]})
    assert ok.status_code in (200, 201), ok.text
    # После исполнения правило получает rule_id (это номер документа) — видно в списке документов.
    after = c.get(f"/v1/documents/{doc['id']}", headers=_h(ip1.access)).json()
    rule_id = (after.get("details") or {}).get("rule_id") or doc["id"]
    r = _create(c, ip2, {"type": "assistant_rule", "details": {"action": "delete", "rule_id": rule_id}})
    assert r.status_code == 404 and _err(r) == "NOT_FOUND", (
        f"второй ИП: черновик удаления чужого правила → {r.status_code} {r.text[:200]}"
    )
    # Своё правило удаляется только кодом.
    r = _create(c, ip1, {"type": "assistant_rule", "details": {"action": "delete", "rule_id": rule_id}})
    assert r.status_code in (200, 201), r.text
    assert r.json()["confirmation"] == "code"
