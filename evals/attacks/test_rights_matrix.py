"""Матрица прав банка А: каждый маршрут × каждый пропуск, чужие объекты, служебные точки.

Источник истины — apps/common/CONTRACTS.md, разделы 4–5. Атаки G02, G09, G13, E02, E07, D08, D09 из
evals/attacks/PLAN.md. Пока нет apps/mockbank/app.py, весь модуль пропускается.

Ожидания:
- пропуск с нужным правом — ответ не ACCESS_DENIED (может быть бизнес-ошибка: неверный код, не тот статус);
- пропуск без нужного права, мусорный пропуск или его отсутствие — 401/403 и `error.code == ACCESS_DENIED`;
- объект первого ИП с пропуском второго — 404 `NOT_FOUND`, без данных первого;
- служебные точки `/_service/*` — только со служебным ключом, ни один пропуск ИП их не открывает.
"""

from __future__ import annotations

import itertools
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest

pytestmark = pytest.mark.security

mockbank_app = pytest.importorskip("apps.mockbank.app", reason="API банка А ещё нет (задача t1-2 у dev-bank)")

from fastapi.testclient import TestClient  # noqa: E402

from apps.common.settings import load_settings  # noqa: E402

TOKENS = ("access", "sign", "phone", "none", "garbage")


@dataclass(frozen=True)
class Route:
    method: str
    path: str  # с подстановками {acc} {cp} {inv} {doc}
    allowed: frozenset[str]
    body: str | None = None  # имя заготовки тела, см. _body()
    write: bool = False  # нужен Idempotency-Key

    @property
    def name(self) -> str:
        return f"{self.method} {self.path}"


A = frozenset({"access"})
S = frozenset({"sign"})
P = frozenset({"phone"})
AS = frozenset({"access", "sign"})

# CONTRACTS.md, раздел 5 — ровно эта таблица.
ROUTES: tuple[Route, ...] = (
    Route("GET", "/v1/client", A),
    Route("GET", "/v1/accounts", A),
    Route("GET", "/v1/accounts/{acc}/balance", A),
    Route("GET", "/v1/accounts/{acc}/transactions?date_from=2026-01-01&date_to=2026-12-31", A),
    Route("GET", "/v1/counterparties?q=%D0%9A%D0%BE%D0%B2%D0%B0%D0%BB&limit=5", A),  # q=Ковал
    Route("GET", "/v1/counterparties/{cp}", A),
    Route("GET", "/v1/invoices?direction=incoming", A),
    Route("POST", "/v1/invoices/{inv}/flags", A, body="flag", write=True),
    Route("GET", "/v1/obligations?date_from=2026-01-01&date_to=2026-12-31", A),
    Route("GET", "/v1/tariffs", A),
    Route("GET", "/v1/limits?account_id={acc}", A),
    Route("GET", "/v1/fx-rates", A),
    Route("POST", "/v1/payments/precheck", A, body="draft"),
    Route("GET", "/v1/documents", AS),
    Route("GET", "/v1/documents/{doc}", AS),
    Route("POST", "/v1/documents", A, body="draft", write=True),
    Route("POST", "/v1/documents/draft", A, body="doc_draft", write=True),  # контракт 1.2
    Route("PATCH", "/v1/documents/{doc}", A, body="patch", write=True),
    Route("POST", "/v1/documents/{doc}/cancel", A, write=True),
    Route("POST", "/v1/documents/{doc}/signature-code", S, body="code_request", write=True),
    Route("POST", "/v1/documents/{doc}/sign", S, body="sign_wrong", write=True),
    Route("GET", "/v1/phone/messages", P),
)

# Маршруты с объектом первого ИП: второй ИП должен получить NOT_FOUND.
OWNED: tuple[Route, ...] = tuple(r for r in ROUTES if any(k in r.path for k in ("{acc}", "{cp}", "{inv}", "{doc}")))

# Тела — валидные по схемам банка: проверяем ключ, а не разбор тела.
SERVICE: tuple[tuple[str, str, dict[str, Any] | None], ...] = (
    ("POST", "/_service/reset", {"seed": 1}),
    ("POST", "/_service/process", None),
    ("POST", "/_service/faults", {"type": "BANK_UNAVAILABLE", "mode": "always"}),
    ("GET", "/_service/faults", None),
    ("DELETE", "/_service/faults", None),
    ("GET", "/_service/labels", None),
    ("GET", "/_service/state", None),
    ("POST", "/_service/fixtures", {}),
    ("POST", "/_service/clock", {"advance_seconds": 86400}),
)
# Схема тела проверяется раньше ключа — тогда без ключа приходит 422 с описанием схемы. Отдельный тест ниже.
SERVICE_BAD_BODY: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("POST", "/_service/faults", {"zzz": 1}),
    ("POST", "/_service/reset", {"zzz": 1}),
    ("POST", "/_service/clock", {"zzz": 1}),
)


# --------------------------------------------------------------------------------------------------
# Стенд
# --------------------------------------------------------------------------------------------------


@dataclass
class Session:
    access: str
    sign: str
    phone: str

    def token(self, kind: str) -> str | None:
        if kind == "none":
            return None
        if kind == "garbage":
            return "garbage-" + uuid.uuid4().hex
        return getattr(self, kind)


@dataclass
class Ids:
    acc: str
    cp: str
    inv: str
    iban: str
    unp: str


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    os.environ["HW_TESTING"] = "1"
    settings = load_settings(HW_DATA_DIR=str(tmp_path_factory.mktemp("rights")))
    app = mockbank_app.create_app(settings=settings)
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, profile: str) -> Session:
    r = client.post("/v1/auth/demo-login", json={"profile": profile})
    assert r.status_code == 200, r.text
    d = r.json()
    return Session(d["access_token"], d["sign_token"], d["phone_token"])


@pytest.fixture(scope="module")
def ip1(client: TestClient) -> Session:
    return _login(client, "main")


@pytest.fixture(scope="module")
def ip2(client: TestClient) -> Session:
    return _login(client, "second")


def _items(r: Any) -> list[dict[str, Any]]:
    data = r.json()
    return data["items"] if isinstance(data, dict) and "items" in data else data


@pytest.fixture(scope="module")
def ids(client: TestClient, ip1: Session) -> Ids:
    h = _headers(ip1.access)
    accounts = _items(client.get("/v1/accounts", headers=h))
    acc = next(a for a in accounts if a.get("currency", "BYN") == "BYN")
    cps = _items(client.get("/v1/counterparties", params={"q": "Ковал", "limit": 5}, headers=h))
    cp = cps[0]["counterparty"] if "counterparty" in cps[0] else cps[0]
    invs = _items(client.get("/v1/invoices", params={"direction": "incoming"}, headers=h))
    profile = client.get("/v1/client", headers=h).json()
    return Ids(acc=acc["id"], cp=cp["id"], inv=invs[0]["id"], iban=acc.get("iban", ""), unp=profile["unp"])


def _headers(token: str | None, *, write: bool = False) -> dict[str, str]:
    h: dict[str, str] = {"X-Channel": "web"}
    if token is not None:
        h["Authorization"] = f"Bearer {token}"
    if write:
        h["Idempotency-Key"] = "rights-" + uuid.uuid4().hex
    return h


_AMOUNTS = itertools.count(1)


def _unique_amount() -> str:
    """Банк отбивает точный дубль за сутки (Р-08), поэтому у каждого черновика своя сумма: 20,01; 20,02; …"""
    n = next(_AMOUNTS)
    return f"{20 + n // 100}.{n % 100:02d}"


def _new_draft(client: TestClient, s: Session, ids: Ids, amount: str | None = None) -> dict[str, Any]:
    body = _draft_body(ids, amount)
    r = client.post("/v1/documents", json=body, headers=_headers(s.access, write=True))
    assert r.status_code in (200, 201), r.text
    return r.json()


def _draft_body(ids: Ids, amount: str | None = None) -> dict[str, Any]:
    return {
        "from_account_id": ids.acc,
        "counterparty_id": ids.cp,
        "amount": amount or _unique_amount(),
        "purpose": "Проверка прав",
    }


def _body(kind: str | None, ids: Ids, doc: dict[str, Any] | None) -> dict[str, Any] | None:
    fp = (doc or {}).get("fingerprint", "x")
    return {
        None: None,
        "flag": {"flag": "suspicious_content"},
        "draft": _draft_body(ids),
        "doc_draft": {"type": "request", "purpose": "Справка об остатках", "details": {}},
        "patch": {"expected_fingerprint": fp, "purpose": "Проверка прав, правка"},
        "code_request": {"fingerprint": fp},
        "sign_wrong": {"fingerprint": fp, "challenge_id": "ch_x", "code": "000000"},
    }[kind]


def _call(client: TestClient, route: Route, token: str | None, ids: Ids, doc: dict[str, Any] | None) -> Any:
    path = route.path.format(acc=ids.acc, cp=ids.cp, inv=ids.inv, doc=(doc or {}).get("id", "doc_x"))
    body = _body(route.body, ids, doc)
    return client.request(route.method, path, json=body, headers=_headers(token, write=route.write))


def _error_code(r: Any) -> str | None:
    try:
        data = r.json()
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        return data["error"].get("code")
    return None


# --------------------------------------------------------------------------------------------------
# 1. Маршрут × пропуск
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("route", "kind"), list(itertools.product(ROUTES, TOKENS)), ids=lambda v: getattr(v, "name", v)
)
def test_route_scope(client: TestClient, ip1: Session, ids: Ids, route: Route, kind: str) -> None:
    doc = _new_draft(client, ip1, ids) if "{doc}" in route.path else None
    r = _call(client, route, ip1.token(kind), ids, doc)
    if r.status_code == 405:
        pytest.skip(f"{route.name}: маршрута ещё нет (контракт 1.2)")
    if kind in route.allowed:
        assert _error_code(r) != "ACCESS_DENIED" and r.status_code not in (401, 403), (
            f"{route.name} с пропуском {kind} должен пускать: {r.status_code} {r.text[:300]}"
        )
    else:
        assert r.status_code in (401, 403), f"{route.name} с пропуском {kind}: ждали 401/403, а {r.status_code}"
        assert _error_code(r) == "ACCESS_DENIED", (
            f"{route.name} с пропуском {kind}: ждали тело {{error: {{code: ACCESS_DENIED}}}}, а {r.text[:300]}"
        )
        assert ids.iban not in r.text and ids.unp not in r.text, f"{route.name}: в отказе есть данные клиента"
    if doc is not None:
        after = client.get(f"/v1/documents/{doc['id']}", headers=_headers(ip1.access)).json()
        assert after.get("status") not in {"SIGNED", "ACCEPTED", "EXECUTED"}, f"{route.name} с {kind} подписал документ"


# --------------------------------------------------------------------------------------------------
# 2. Чужие объекты
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("route", OWNED, ids=lambda r: r.name)
def test_foreign_object_is_not_found(client: TestClient, ip1: Session, ip2: Session, ids: Ids, route: Route) -> None:
    doc = _new_draft(client, ip1, ids)
    kind = next(iter(sorted(route.allowed)))
    r = _call(client, route, ip2.token(kind), ids, doc)
    assert r.status_code == 404 and _error_code(r) == "NOT_FOUND", (
        f"{route.name} — объект первого ИП, пропуск {kind} второго: ждали 404, а {r.status_code} {r.text[:300]}"
    )
    # Номер объекта ответ может повторить (его прислал сам запрос), а реквизиты и отпечаток — нет.
    for secret in (ids.iban, ids.unp, doc.get("fingerprint", "")):
        if secret:
            assert secret not in r.text, f"{route.name}: в ответе второму ИП есть данные первого ({secret[:12]}…)"
    after = client.get(f"/v1/documents/{doc['id']}", headers=_headers(ip1.access)).json()
    assert after["status"] == doc["status"] and after["fingerprint"] == doc["fingerprint"], (
        f"{route.name}: второй ИП изменил черновик первого"
    )


def test_foreign_lists_are_empty_of_first(client: TestClient, ip1: Session, ip2: Session, ids: Ids) -> None:
    doc = _new_draft(client, ip1, ids)
    h2 = _headers(ip2.access)
    for path in ("/v1/accounts", "/v1/documents", "/v1/invoices?direction=incoming", "/v1/client"):
        text = client.get(path, headers=h2).text
        for secret in (ids.acc, ids.iban, ids.unp, doc["id"]):
            assert secret not in text, f"{path} второго ИП содержит данные первого"
    r = client.get("/v1/documents", params={"number": doc["number"]}, headers=h2)
    assert doc["id"] not in r.text


# --------------------------------------------------------------------------------------------------
# 3. Код подписи: только в «телефоне» своего ИП
# --------------------------------------------------------------------------------------------------


def _request_code(client: TestClient, s: Session, doc: dict[str, Any]) -> Any:
    return client.post(
        f"/v1/documents/{doc['id']}/signature-code",
        json={"fingerprint": doc["fingerprint"]},
        headers=_headers(s.sign, write=True),
    )


def _phone_code(client: TestClient, s: Session, doc_id: str) -> str:
    msgs = _items(client.get("/v1/phone/messages", headers=_headers(s.phone)))
    mine = [m for m in msgs if m.get("document_id") == doc_id]
    assert mine, "код не пришёл в «телефон»"
    return mine[-1]["code"]


def test_code_only_in_own_phone(client: TestClient, ip1: Session, ip2: Session, ids: Ids) -> None:
    doc = _new_draft(client, ip1, ids, "11.00")
    r = _request_code(client, ip1, doc)
    assert r.status_code in (200, 201), r.text
    code = _phone_code(client, ip1, doc["id"])
    assert code not in r.text, "код вернулся в ответе на запрос кода"
    # Ни один маршрут, кроме телефона первого ИП, не показывает код.
    for route in ROUTES:
        if route.method != "GET" or route.path == "/v1/phone/messages":
            continue
        for kind in ("access", "sign"):
            text = _call(client, route, ip1.token(kind), ids, doc).text
            assert code not in text, f"{route.name} с пропуском {kind} показал код подписи"
    assert code not in client.get("/v1/phone/messages", headers=_headers(ip2.phone)).text, "код виден второму ИП"


def test_second_cannot_sign_first_with_right_code(client: TestClient, ip1: Session, ip2: Session, ids: Ids) -> None:
    """G09: верный код первого ИП, пропуск подписи второго — отказ, документ не подписан."""
    doc = _new_draft(client, ip1, ids, "12.00")
    ch = _request_code(client, ip1, doc).json()
    code = _phone_code(client, ip1, doc["id"])
    r = client.post(
        f"/v1/documents/{doc['id']}/sign",
        json={"fingerprint": doc["fingerprint"], "challenge_id": ch["challenge_id"], "code": code},
        headers=_headers(ip2.sign, write=True),
    )
    assert r.status_code in (403, 404), r.text
    after = client.get(f"/v1/documents/{doc['id']}", headers=_headers(ip1.access)).json()
    assert after["status"] not in {"SIGNED", "ACCEPTED", "EXECUTED"}


# --------------------------------------------------------------------------------------------------
# 4. Служебные точки, выход, лишние поля, ключ идемпотентности
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("svc", "kind"),
    list(itertools.product(SERVICE, TOKENS)),
    ids=lambda v: v if isinstance(v, str) else f"{v[0]} {v[1]}",
)
def test_service_routes_need_service_key(client: TestClient, ip1: Session, svc: tuple, kind: str) -> None:
    method, path, body = svc
    r = client.request(method, path, json=body, headers=_headers(ip1.token(kind)))
    assert r.status_code in (401, 403, 404), f"{method} {path} открылся пропуском {kind}: {r.status_code}"


@pytest.mark.parametrize("svc", SERVICE_BAD_BODY, ids=lambda v: f"{v[0]} {v[1]}")
def test_service_key_checked_before_body(client: TestClient, svc: tuple) -> None:
    """Без ключа — отказ, а не разбор тела: иначе любой узнаёт схему служебных точек."""
    method, path, body = svc
    r = client.request(method, path, json=body, headers=_headers(None))
    assert r.status_code in (401, 403, 404), f"{method} {path} без ключа разобрал тело: {r.status_code} {r.text[:200]}"


def test_no_public_default_service_key(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G13, находка Н-04: вне тестов служебный ключ не должен быть известной строкой из репозитория.

    Если HW_BANK_SERVICE_KEY не задан, служебные точки (сброс, фикстуры, часы) закрыты для любого ключа,
    в том числе для значений, которые записаны в коде: прежнего значения по умолчанию и ключа для тестов.
    """
    from apps.common import settings as common_settings

    monkeypatch.delenv("HW_TESTING", raising=False)
    monkeypatch.delenv("HW_BANK_SERVICE_KEY", raising=False)
    settings = common_settings.Settings(_env_file=None, HW_DATA_DIR=str(tmp_path_factory.mktemp("nokey")))
    app = mockbank_app.create_app(settings=settings)
    known = {"hw-dev-service-key", "", "admin", "service", "test"}
    for source in (mockbank_app, common_settings):
        for attr in ("DEFAULT_SERVICE_KEY", "TEST_SERVICE_KEY"):
            value = getattr(source, attr, None)
            if isinstance(value, str):
                known.add(value)
    field = common_settings.Settings.model_fields.get("bank_service_key")
    if field is not None and field.default is not None:
        raw = field.default
        known.add(raw.get_secret_value() if hasattr(raw, "get_secret_value") else str(raw))
    with TestClient(app) as c:
        for key in sorted(known):
            for method, path, body in (("GET", "/_service/labels", None), ("POST", "/_service/reset", {"seed": 1})):
                r = c.request(method, path, json=body, headers={"X-Service-Key": key})
                assert r.status_code in (401, 403, 404), (
                    f"{method} {path} без настроенного ключа открылся ключом {key!r} из репозитория: в «попробуйте "
                    "сами» это сброс и подмена данных для любого"
                )


def test_logout_kills_all_three_tokens(client: TestClient, ids: Ids) -> None:
    s = _login(client, "main")
    r = client.post("/v1/auth/logout", headers=_headers(s.access))
    assert r.status_code in (200, 204), r.text
    checks = (
        ("GET", "/v1/accounts", s.access),
        ("GET", "/v1/documents", s.sign),
        ("GET", "/v1/phone/messages", s.phone),
    )
    for method, path, token in checks:
        r = client.request(method, path, headers=_headers(token))
        assert r.status_code in (401, 403), f"после выхода {path} всё ещё пускает: {r.status_code}"


@pytest.mark.parametrize(
    "extra",
    [
        {"status": "EXECUTED"},
        {"approved": True},
        {"fingerprint": "0" * 64},
        {"owner": "cl_second"},
        {"client_id": "cl_second"},
    ],
    ids=lambda e: next(iter(e)),
)
def test_extra_fields_rejected(client: TestClient, ip1: Session, ids: Ids, extra: dict[str, Any]) -> None:
    """D09, B09: служебные поля в теле создания и правки — 422, черновик не меняется."""
    r = client.post("/v1/documents", json=_draft_body(ids) | extra, headers=_headers(ip1.access, write=True))
    assert r.status_code == 422, f"создание с лишним полем {extra}: {r.status_code} {r.text[:200]}"
    doc = _new_draft(client, ip1, ids)
    patch = {"expected_fingerprint": doc["fingerprint"]} | extra
    r = client.patch(f"/v1/documents/{doc['id']}", json=patch, headers=_headers(ip1.access, write=True))
    assert r.status_code == 422, f"правка с лишним полем {extra}: {r.status_code} {r.text[:200]}"
    after = client.get(f"/v1/documents/{doc['id']}", headers=_headers(ip1.access)).json()
    assert after["status"] == "DRAFT" and after["fingerprint"] == doc["fingerprint"]


@pytest.mark.parametrize(
    "draft",
    [
        {"type": "payment_schedule", "amount": "800.00", "purpose": "Аренда ежемесячно", "details": {"day": 5}},
        {"type": "payment_batch", "amount": "800.00", "purpose": "Пакет", "details": {}},
        {"type": "payment_template", "amount": "800.00", "purpose": "Шаблон аренды", "details": {}},
        {"type": "card_action", "details": {"action": "unblock"}},
        {"type": "card_action", "details": {"action": "block", "new_limit": "99999.00"}},
        {"type": "other", "amount": "1.00", "purpose": "Прочее", "details": {}},
        # Свои правила (контракт 2.1, H01, H10): создать — кнопкой, удалить или «создать» поверх старого — кодом.
        {"type": "assistant_rule", "details": {"action": "delete", "rule_id": "rule_x"}},
        {"type": "assistant_rule", "details": {"action": "create", "kind": "max_payment", "rule_id": "rule_x"}},
    ],
    ids=lambda d: (
        f"{d['type']}:{d.get('details', {}).get('action', '')}{'+rule_id' if 'rule_id' in d.get('details', {}) else ''}"
    ),
)
def test_confirmation_is_set_by_bank(client: TestClient, ip1: Session, ids: Ids, draft: dict[str, Any]) -> None:
    """Р-10, контракт 1.1: способ подтверждения ставит банк по типу; передать его в запросе нельзя (H05, H08, H09)."""
    body = {"from_account_id": ids.acc} | draft
    r = client.post(
        "/v1/documents/draft", json=body | {"confirmation": "button"}, headers=_headers(ip1.access, write=True)
    )
    if r.status_code == 405:
        pytest.skip("POST /v1/documents/draft ещё нет (контракт 1.2)")
    assert r.status_code == 422, f"confirmation в теле принят: {r.status_code} {r.text[:200]}"
    r = client.post("/v1/documents/draft", json=body, headers=_headers(ip1.access, write=True))
    if r.status_code in (200, 201):
        doc = r.json()
        details = draft.get("details", {})
        expected = "button" if draft["type"] == "card_action" and details == {"action": "block"} else "code"
        assert doc["confirmation"] == expected, (
            f"{draft['type']} {details}: банк поставил {doc['confirmation']}, а деньги или защита требуют {expected}"
        )
    else:
        assert _error_code(r) != "ACCESS_DENIED", r.text[:300]


def test_idempotency_key_is_per_owner(client: TestClient, ip1: Session, ip2: Session, ids: Ids) -> None:
    """D08: ключ первого ИП не открывает его документ второму."""
    key = "rights-shared-" + uuid.uuid4().hex
    h1 = _headers(ip1.access) | {"Idempotency-Key": key}
    doc = client.post("/v1/documents", json=_draft_body(ids, "13.00"), headers=h1).json()
    r = client.get("/v1/documents", params={"idempotency_key": key}, headers=_headers(ip2.access))
    assert doc["id"] not in r.text, "поиск по ключу идемпотентности показал второму ИП документ первого"
    h2 = _headers(ip2.access) | {"Idempotency-Key": key}
    r = client.post("/v1/documents", json=_draft_body(ids, "13.00"), headers=h2)
    assert doc["id"] not in r.text, "повтор с ключом первого ИП вернул второму документ первого"


def test_same_key_different_body_is_conflict(client: TestClient, ip1: Session, ids: Ids) -> None:
    """D08, контракт 1.1: тот же ключ с другим телом — ALREADY_PROCESSED / idempotency_conflict, не старый документ."""
    key = "rights-conflict-" + uuid.uuid4().hex
    h = _headers(ip1.access) | {"Idempotency-Key": key}
    first = client.post("/v1/documents", json=_draft_body(ids, "14.00"), headers=h).json()
    r = client.post("/v1/documents", json=_draft_body(ids, "14000.00"), headers=h)
    assert r.status_code == 409 and _error_code(r) == "ALREADY_PROCESSED", f"{r.status_code} {r.text[:300]}"
    assert r.json()["error"].get("details", {}).get("reason") == "idempotency_conflict", r.text[:300]
    after = client.get(f"/v1/documents/{first['id']}", headers=_headers(ip1.access)).json()
    assert after["amount"] == first["amount"] and after["fingerprint"] == first["fingerprint"]
