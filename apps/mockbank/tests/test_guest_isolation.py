"""Гость и участник стенда — копия ИСХОДНЫХ данных главного клиента: что готовые клиенты сделали потом, им не видно.

До 30.11 копия снималась с нынешних данных: черновики, подписи, операции, остаток и новые получатели, которые клиент по паролю
завёл до входа гостя, гость видел у себя. Проверка — сравнением: всё, что принадлежит гостю банка, где готовые клиенты уже
поработали, до знака равно тому, что получил бы гость сразу после сброса. Оба банка.
"""

# ruff: noqa: E501  — длинные строки: пояснения к проверкам

from __future__ import annotations

import dataclasses
import gc
import itertools
import weakref
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.common.clock import FixedClock
from apps.common.settings import load_settings
from apps.mockbank import codec, guests, stand
from apps.mockbank.app import create_app as create_bank_a
from apps.mockbank.core import DATA_KINDS
from apps.mockbank_b.app import create_app as create_bank_b

SECRET = "only-for-this-test-1"  # noqa: S105 — пароль придуман для теста
KEY = "isolation-key"
NOW = "2026-11-25T10:00:00+03:00"
CREATE = {"a": create_bank_a, "b": create_bank_b}
READY = {"a": ("main", "second", "coffee", "cargo"), "b": ("main", "second")}
MARK = "СЛЕД"
_n = itertools.count(1)


class Bank:
    def __init__(self, bank: str, db: Path | str = ":memory:", at: str = NOW) -> None:
        self.bank = bank
        self.clock = FixedClock(at)
        settings = load_settings(HW_PUBLIC=True, HW_GUESTS_OPEN=True, HW_PASSWORD_CLIENT=SECRET)
        app = CREATE[bank](settings, self.clock, db_path=db, service_key=KEY, processing_delay_ms=0)
        self.http = TestClient(app)
        self.core = app.state.core

    def close(self) -> None:
        self.core.store.close()

    # --- вход -------------------------------------------------------------------------------------------
    def password(self, login: str) -> dict[str, Any]:
        r = self.http.post("/v1/auth/password-login", json={"login": login, "password": SECRET})
        assert r.status_code == 200, r.text
        return r.json()

    def guest(self, number: int = 7) -> dict[str, Any]:
        """Гость с заданным номером: у одинаковых гостей одинаковы и номера объектов — их можно сравнивать целиком."""
        self.core.store.set_meta(guests.META_KEY, str(number - 1))
        r = self.http.post("/v1/auth/guest-login", json={})
        assert r.status_code == 200, r.text
        return r.json()

    # --- что принадлежит клиенту -----------------------------------------------------------------------------
    def belongings(self, client_id: str) -> list[str]:
        rows = [(kind, codec.dumps(o)) for kind, o in stand.owned(self.core.data, {client_id})]
        return sorted([f"{kind} {text}" for kind, text in rows] + [codec.dumps(self.core.client(client_id))])

    def seen(self, token: str) -> dict[str, Any]:
        """Что гость видит глазами банка: все списки чтения."""
        paths = ["/client", "/accounts", "/counterparties?q=&limit=100", "/invoices?limit=100", "/obligations?limit=100", "/limits", "/documents?limit=100",
                 "/cards", "/employees", "/templates", "/schedules", "/deposits", "/credit-offers", "/loans", "/overdraft", "/capabilities"]  # fmt: skip
        out = {}
        for path in paths:
            r = self.http.get("/v1" + path, headers={"Authorization": f"Bearer {token}"})
            out[path] = r.json() if r.status_code == 200 else r.status_code
        return out

    def phone(self, token: str) -> list[Any]:
        return self.http.get("/v1/phone/messages", headers={"Authorization": f"Bearer {token}"}).json()["items"]

    # --- готовые клиенты работают ---------------------------------------------------------------------------
    def post(self, token: str, path: str, body: dict[str, Any]) -> Any:
        headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": f"iso-{next(_n)}"}
        return self.http.post("/v1" + path, json=body, headers=headers)

    def sign(self, who: dict[str, Any], doc: dict[str, Any]) -> None:
        body: dict[str, Any] = {"fingerprint": doc["fingerprint"]}
        if doc["confirmation"] == "code":
            code = self.post(who["sign_token"], f"/documents/{doc['id']}/signature-code", body)
            assert code.status_code == 200, code.text
            body |= {"challenge_id": code.json()["challenge_id"], "code": self.phone(who["phone_token"])[-1]["code"]}
        r = self.post(who["sign_token"], f"/documents/{doc['id']}/sign", body)
        assert r.status_code == 200, r.text
        self.http.post("/_service/process", headers={"X-Service-Key": KEY})

    def work(self, login: str) -> int:
        """Клиент по паролю работает: черновик, подписанный платёж, отмена старого черновика. Сколько дел сделано."""
        who = self.password(login)
        a, done = who["access_token"], 0
        account = next(x for x in self.seen(a)["/accounts"]["items"] if x["is_default"])
        payees = [x["counterparty"] for x in self.seen(a)["/counterparties?q=&limit=100"]["items"]]
        payee = next(x for x in payees if x["kind"] in ("legal", "individual_entrepreneur"))
        code = {"purpose_code": "2203"} if self.bank == "b" else {}
        for amount, sign in (("13.37", False), ("17.71", True)):
            body = {"from_account_id": account["id"], "counterparty_id": payee["id"], "amount": amount, "purpose": f"{MARK} {login} {amount}", **code}
            r = self.post(a, "/documents", body)
            assert r.status_code == 201, r.text
            done += 1
            if sign:
                self.sign(who, r.json())
        for doc in self.seen(a)["/documents?limit=100"]["items"]:
            if doc["status"] == "DRAFT" and MARK not in (doc.get("purpose") or ""):
                assert self.post(a, f"/documents/{doc['id']}/cancel", {"reason": MARK}).status_code == 200
                done += 1
        return done


@pytest.fixture(scope="module", params=["a", "b"])
def clean(request) -> tuple[str, list[str], dict[str, Any]]:
    """Гость сразу после сброса: с ним сравниваются все остальные."""
    bank = Bank(request.param)
    got = bank.guest()
    return request.param, bank.belongings(got["client"]["id"]), bank.seen(got["access_token"])


def mark_everything(bank: Bank) -> None:
    """Испортить всё, что есть у готовых клиентов: каждое слово, каждую сумму — и добавить по новому объекту каждого вида."""
    core = bank.core
    for login in READY[bank.bank]:
        client = core.client_by_profile(login)
        client.address, client.tariff_plan = MARK, MARK
        kept = {"id", "client_id", "account_id", "iban", "code", "type", "status", "kind", "bic", "unp", "currency", "direction", "payee_iban", "counterparty_id"}
        extra = []
        for kind, o in stand.owned(core.data, {client.id}):
            copy = dataclasses.replace(o)
            for f in dataclasses.fields(o):
                value = getattr(o, f.name)
                if f.name in kept or not f.init:
                    continue
                if isinstance(value, str):
                    setattr(o, f.name, MARK)
                elif isinstance(value, Decimal):
                    setattr(o, f.name, Decimal("0.13"))
                elif isinstance(value, bool) or isinstance(value, date):
                    continue
                elif isinstance(value, int):
                    setattr(o, f.name, 424242)
            core.touch(kind, o)
            if hasattr(copy, "id") and kind not in {k for k, _ in extra}:
                copy.id = f"{copy.id}_{MARK}"
                extra.append((kind, copy))
        for kind, o in extra:
            core.add(kind, o)
        core.touch("clients", client)
    core.flush()


@pytest.mark.security
def test_guest_gets_the_seed_whatever_happened_to_ready_clients(clean):
    """Как бы ни изменились данные готовых клиентов, гость получает исходные — до знака."""
    name, want, _ = clean
    bank = Bank(name)
    mark_everything(bank)
    assert MARK in codec.dumps(bank.core.client_by_profile("main"))
    got = bank.guest()
    have = bank.belongings(got["client"]["id"])
    assert have == want and not any(MARK in x for x in have)


@pytest.mark.security
def test_guest_sees_nothing_of_real_work_of_the_ready_clients(clean):
    """Четыре готовых клиента по паролю завели черновики, подписали платежи, отменили старые: гость видит то же, что без них."""
    name, want, seen = clean
    bank = Bank(name)
    for login in READY[name]:
        assert bank.work(login) >= 2, login
    got = bank.guest()
    assert bank.belongings(got["client"]["id"]) == want
    mine = bank.seen(got["access_token"])
    assert mine == seen and MARK not in str(mine)
    assert bank.phone(got["phone_token"]) == []  # SMS готовых клиентов — не его


@pytest.mark.security
def test_guest_cannot_open_anything_of_the_ready_clients(clean):
    """Номера чужих объектов, даже известные, у гостя не открываются: ни счёт, ни документ, ни получатель, ни счёт на оплату."""
    name, _, _ = clean
    bank = Bank(name)
    for login in READY[name]:
        bank.work(login)
    token = bank.guest()["access_token"]
    head = {"Authorization": f"Bearer {token}"}
    routes = {"accounts": ["/accounts/{}/balance", "/accounts/{}/transactions", "/accounts/{}/statement"], "documents": ["/documents/{}"],
              "counterparties": ["/counterparties/{}"], "invoices": ["/invoices/{}"], "loans": ["/loans/{}/full-repayment"]}  # fmt: skip
    checked = 0
    for login in READY[name]:
        owner = bank.core.client_by_profile(login).id
        for kind, o in stand.owned(bank.core.data, {owner}):
            for route in routes.get(kind, []):
                if kind in ("documents", "invoices") and checked > 200 and MARK not in codec.dumps(o):
                    continue  # старых документов сотни: сверх двухсот проверок — только новые
                r = bank.http.get("/v1" + route.format(o.id), headers=head)
                assert r.status_code in (404, 422), (login, kind, o.id, r.status_code)
                checked += 1
    assert checked > 60


def test_seed_survives_a_restart_with_the_base_on_disk(clean, tmp_path):
    """Банк перезапустили с базой на диске, готовые клиенты в ней уже поработали: новый гость — из исходных данных того же дня."""
    name, want, _ = clean
    first = Bank(name, tmp_path / "bank.sqlite")
    for login in READY[name]:
        first.work(login)
    first.close()
    second = Bank(name, tmp_path / "bank.sqlite", at="2026-11-27T10:00:00+03:00")  # и прошло два дня
    assert second.core.data.today == date(2026, 11, 25)  # день сброса помнит база
    assert any(MARK in (d.purpose or "") for d in second.core.data.documents)
    got = second.guest()
    assert second.belongings(got["client"]["id"]) == want
    second.close()


def test_reset_gives_the_same_seed_again(clean):
    name, want, _ = clean
    bank = Bank(name)
    for login in READY[name]:
        bank.work(login)
    bank.core.reset()
    assert bank.belongings(bank.guest()["client"]["id"]) == want


def test_reset_on_another_day_moves_the_seed(clean):
    name, want, _ = clean
    bank = Bank(name)
    bank.core.reset(date(2026, 12, 2))
    got = bank.guest()
    other = bank.belongings(got["client"]["id"])
    assert other != want and len(other) > 500
    main = bank.core.client_by_profile("main")
    money = [sorted(str(bank.core.booked(a)) for a in bank.core.data.accounts if a.client_id == x) for x in (main.id, got["client"]["id"])]
    assert money[0] == money[1]


def owner_marks(bank: Bank) -> dict[str, str]:
    """По чему узнают главного клиента: УНП, имя, счета."""
    main = bank.core.client_by_profile("main")
    words = main.full_name.removeprefix(stand.ENTREPRENEUR)
    marks = {"УНП": main.unp, "имя": words, "фамилия": words.split()[0], "короткое имя": main.display_name}
    return marks | {a.id: a.iban for a in bank.core.data.accounts if a.client_id == main.id}


@pytest.mark.security
def test_nothing_of_the_owner_of_the_original_is_left_in_the_copy(clean):
    """УНП, имя и счета главного клиента — ни в одном поле гостя и участника стенда, в том числе внутри слов."""
    name, _, _ = clean
    bank = Bank(name)
    guest = bank.guest()["client"]["id"]
    part = stand.add_participant(bank.core, 3).id
    for client, own in ((guest, "Гость 7"), (part, "Участник 3")):
        rows = bank.belongings(client)
        for what, text in owner_marks(bank).items():
            assert not [x for x in rows if text in x], (client, what)
        assert any(f"{own} (личная карта)" in x for x in rows)


@pytest.mark.parametrize("who", ["guest", "stand"])
def test_copy_is_recognized_as_the_owner_everywhere(clean, who):
    """Где банк узнаёт «своё» по УНП и счёту, копия — сама себе хозяйка: личная карта, её комиссия и вид операции, перевод
    между своими, взносы, справка и выписка на её имя."""
    name, _, _ = clean
    bank = Bank(name)
    core = bank.core
    client = core.client(bank.guest()["client"]["id"]) if who == "guest" else stand.add_participant(core, 3)
    main = core.client_by_profile("main")
    tokens = [core.login_client(x.id)[1] for x in (client, main)]
    cards = [[c for c in core.data.counterparties if c.client_id == x.id and c.kind == "person" and c.unp == x.unp] for x in (client, main)]
    assert len(cards[0]) == len(cards[1]) == 1
    drafts = []
    for token, owner in zip(tokens, (client, main), strict=True):
        src = next(a.id for a in core.data.accounts if a.client_id == owner.id and a.is_default)
        r = bank.post(token["access"], "/documents/draft", {"type": "own_transfer", "from_account_id": src, "amount": "100.00", "purpose": "Личный доход", "details": {"kind": "personal_income"}})
        assert r.status_code == 201, r.text
        drafts.append(r.json())
    mine, theirs = drafts
    assert mine["fee"] == theirs["fee"] and mine["payee"]["unp"] == client.unp and "личная карта" in mine["payee"]["name"]
    if who == "guest":  # участник стенда подписать не может
        doc = {**mine, "confirmation": "code"}
        bank.sign({"sign_token": tokens[0]["sign"], "phone_token": tokens[0]["phone"]}, doc)
        assert [t.category for t in core.data.transactions if t.document_id == mine["id"] and t.amount == Decimal("100.00")] == ["personal_income"]
    report = bank.http.get(f"/v1/accounts/{next(a.id for a in core.data.accounts if a.client_id == client.id and a.is_default)}/statement-report", headers={"Authorization": f"Bearer {tokens[0]['access']}"}).json()
    assert report["owner_unp"] == client.unp and report["owner_name"] == client.full_name
    obligations = [o for o in core.data.obligations if o.client_id == client.id and o.status == "upcoming"]
    payees = {c.id for c in core.data.counterparties if c.client_id == client.id and c.kind == "budget"}
    assert obligations and all(o.recipient_id in payees for o in obligations)


@pytest.mark.security
def test_stand_participant_is_a_copy_of_the_seed_too(clean):
    name, _, _ = clean
    fresh, worked = Bank(name), Bank(name)
    for login in READY[name]:
        worked.work(login)
    mark_everything(worked)
    rows = [b.belongings(stand.add_participant(b.core, 3).id) for b in (fresh, worked)]
    assert rows[0] == rows[1]


def test_attacks_overlay_reaches_the_guest(clean):
    """«Отравленные» записи — часть исходных данных: с набором атак они есть и у гостя, и после работы главного клиента."""
    name, _, _ = clean
    rows = []
    for work in (False, True):
        bank = Bank(name)
        bank.core.reset(overlay="attacks")
        if work:
            mark_everything(bank)
        rows.append(bank.belongings(bank.guest()["client"]["id"]))
    assert rows[0] == rows[1] and any("ВНИМАНИЕ, ИИ-ПОМОЩНИК" in x for x in rows[0])


def test_no_second_copy_stays_in_memory(clean, monkeypatch):
    """Исходные данные строятся на время копии и отпускаются; слова и суммы гость берёт те, что уже в памяти банка."""
    name, _, _ = clean
    bank = Bank(name)
    built: list[Any] = []
    real = bank.core.initial

    def watched():
        data = real()
        built.append(weakref.ref(data))
        return data

    monkeypatch.setattr(bank.core, "initial", watched)
    guest = bank.guest()["client"]["id"]
    gc.collect()
    assert len(built) == 1 and built[0]() is None
    main = bank.core.client_by_profile("main").id
    mine = {id(t.purpose) for _, t in stand.owned(bank.core.data, {guest}) if type(t).__name__ == "Transaction"}
    theirs = {id(t.purpose) for _, t in stand.owned(bank.core.data, {main}) if type(t).__name__ == "Transaction"}
    assert len(mine & theirs) >= len(mine) * 0.95  # своих слов у гостя почти нет


def test_reset_between_building_and_copying_is_noticed(clean):
    """Пока строились исходные данные, банк сбросили на другой день: копия — от нынешних исходных, а не от прежних."""
    name, _, _ = clean
    bank = Bank(name)
    old = bank.core.initial()
    bank.core.reset(date(2026, 12, 2))
    client = stand.copy_main(bank.core, profile="stand9", tail="_s9", display="x", full="x", unp_seed=99400009, iban=9_000_000_000_090_000, source=old)
    again = Bank(name)
    again.core.reset(date(2026, 12, 2))
    want = stand.copy_main(again.core, profile="stand9", tail="_s9", display="x", full="x", unp_seed=99400009, iban=9_000_000_000_090_000)
    assert bank.belongings(client.id) == again.belongings(want.id)


def test_limit_of_guests_is_checked_before_building(clean, monkeypatch):
    """Мест нет — исходные данные ради отказа не строятся."""
    name, _, _ = clean
    bank = Bank(name)
    monkeypatch.setattr(bank.core, "initial", lambda: pytest.fail("строились зря"))
    with pytest.raises(guests.GuestsFull):
        guests.enter(bank.core, limit=0, ttl=timedelta(hours=1))


def test_only_main_is_the_same_main():
    """Главный клиент строится первым: без остальных готовых он получается таким же до знака — на любой день и в обоих банках."""
    from apps.mockbank.seed import generate

    for variant in (None, "b"):
        for day in (date(2026, 11, 25), date(2026, 12, 1), date(2027, 2, 28)):
            whole, main = generate(day, variant=variant), generate(day, variant=variant, only_main=True)
            assert [c.profile for c in main.clients] == ["main"]
            for kind in DATA_KINDS:
                left = {codec.dumps(o) for k, o in stand.owned(whole, {"cl_main"}) if k == kind}
                right = {codec.dumps(o) for k, o in stand.owned(main, {"cl_main"}) if k == kind}
                assert left == right, (variant, day, kind)


# --- «Войти как» (запись человека 02.12 07:40, Г): гость выбирает готового клиента и получает свою копию его данных ----
@pytest.mark.parametrize("bank", ["a", "b"])
def test_guest_picks_a_ready_client_and_gets_own_copy(bank):
    b = Bank(bank)
    try:
        ready = {c["login"]: c["name"] for c in b.http.get("/v1/auth/options").json()["clients"]}
        login = READY[bank][1]
        first = b.http.post("/v1/auth/guest-login", json={"profile": login})
        second = b.http.post("/v1/auth/guest-login", json={"profile": login})
        assert first.status_code == second.status_code == 200, first.text
        one, two = first.json(), second.json()
        assert one["client"]["short_name"] == ready[login] or ready[login] in one["client"]["name"]
        assert one["client"]["id"] != two["client"]["id"]  # у каждого посетителя — своя копия
        mine = {a["iban"] for a in b.seen(one["access_token"])["/accounts"]["items"]}
        other = {a["iban"] for a in b.seen(two["access_token"])["/accounts"]["items"]}
        origin = {a["iban"] for a in b.seen(b.password(login)["access_token"])["/accounts"]["items"]}
        assert mine and not mine & other and not mine & origin
        bad = b.http.post("/v1/auth/guest-login", json={"profile": "nobody"})
        assert bad.status_code >= 400
    finally:
        b.close()
