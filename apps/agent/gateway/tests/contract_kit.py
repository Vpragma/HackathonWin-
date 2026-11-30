"""Договорный набор для любого переходника: один и тот же список проверок, какой бы банк ни стоял за проводом.

Как подключить новый переходник (это делает и заготовка `scripts/new_bank_adapter.py`):

    class TestBankX(AdapterContract):
        @pytest.fixture
        def case(self) -> AdapterCase:
            return AdapterCase("bank_x", make=BankXGateway, transport=lambda: ..., token="…")

Набор не знает, какие в банке данные: счёт, контрагента и документы он берёт из самого банка. Чего в API банка нет,
переходник объявляет в `COVERAGE` («нет в API») — такой метод обязан честно отказать и ничего не послать. Что нельзя
проверить из-за самого API, переходник объявляет в `GAP_CODES`: проверка пропускается с этой причиной, а не молча.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from apps.agent.gateway.adapter_kit import NOT_IN_API
from apps.common.bank import (
    DRAFT_METHODS,
    READ_METHODS,
    SIGN_METHODS,
    Account,
    BankError,
    BankErrorCode,
    BankGateway,
    Counterparty,
    DocStatus,
    PaymentDraftInput,
)
from apps.common.bank_caps import CAPS_READ_METHODS, BankGatewayCaps
from apps.common.bank_money import MONEY_READ_METHODS, BankGatewayMoney
from apps.common.bank_wave2 import WAVE2_READ_METHODS, BankGatewayWave2
from apps.common.clock import MINSK
from apps.common.operations import FORBIDDEN_NAME_PARTS

E = BankErrorCode
Z = Decimal("0.00")
OPTIONAL_READS = WAVE2_READ_METHODS | MONEY_READ_METHODS | CAPS_READ_METHODS
ALL_METHODS = (READ_METHODS | DRAFT_METHODS | OPTIONAL_READS) - SIGN_METHODS
API, FALLBACK, ABSENT = "банк", "замена", "нет в API"
CLOSED = (E.NOT_FOUND, E.ACCESS_DENIED)
ODD_IDS = ("../accounts", "x/sign?", "x?y=1", "x#y", "x y", "..", "%2e%2e")


@dataclass
class AdapterCase:
    """Переходник под проверкой: как его собрать, где банк и с какими пропусками ходить."""

    name: str
    make: Callable[..., Any]  # (httpx-клиент, пропуск, trace_id=…) → шлюз
    transport: Callable[[], httpx.AsyncBaseTransport]
    token: str
    other_token: str | None = None
    sign_token: str | None = None
    base_url: str = "http://bank.test"
    today: date = date(2026, 11, 25)
    stateful: bool = True  # настоящий банк или его имитация: помнит созданное. False — ответы по образцам описания
    coverage: dict[str, str] = field(default_factory=dict)
    gaps: frozenset[str] = frozenset()

    def gateway(self, transport: httpx.AsyncBaseTransport | None = None, token: str | None = None) -> Any:
        client = httpx.AsyncClient(base_url=self.base_url, transport=transport or self.transport())
        return self.make(client, token or self.token, trace_id="tr_contract")

    def how(self, method: str) -> str:
        coverage = self.coverage or getattr(self.make, "COVERAGE", {})
        return coverage.get(method, API)

    def need(self, *methods: str) -> None:
        absent = [m for m in methods if self.how(m) == ABSENT]
        if absent:
            pytest.skip(f"в API банка нет: {', '.join(absent)}")

    def gap(self, code: str, why: str) -> None:
        if code in (self.gaps | frozenset(getattr(self.make, "GAP_CODES", ()))):
            pytest.skip(f"{why} — записано в GAP_CODES переходника ({code})")

    def need_state(self) -> None:
        if not self.stateful:
            pytest.skip("банк-образец не помнит созданное: проверяется на живом API или имитации")


class Recorder(httpx.AsyncBaseTransport):
    """Пропускает запросы в банк и запоминает их."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.seen: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        return await self.inner.handle_async_request(request)


class Broken(httpx.AsyncBaseTransport):
    """Ломает ответы банка: исключением или подменой ответа. `writes` — ломать только записи, чтение идёт в банк."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport,
        *,
        error: type[httpx.TransportError] | None = None,
        reply: Callable[[], httpx.Response] | None = None,
        writes: bool = False,
    ) -> None:
        self.inner, self.error, self.reply, self.writes = inner, error, reply, writes
        self.hits = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self.writes and request.method == "GET":
            return await self.inner.handle_async_request(request)
        self.hits += 1
        if self.error is not None:
            raise self.error("сбой провода", request=request)
        assert self.reply is not None
        return self.reply()


@dataclass
class Seed:
    """Что взято из самого банка: по этим объектам идут проверки."""

    account: Account
    counterparty: Counterparty | None = None
    document_id: str | None = None
    invoice_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)  # обязательные поля платежа этого банка


async def seed_of(case: AdapterCase) -> Seed:
    gw = case.gateway()
    accounts = await gw.list_accounts()
    assert accounts, "у клиента нет ни одного счёта — проверять не на чем"
    byn = [a for a in accounts if a.currency.value == "BYN" and a.kind in ("current", "card", "currency")]
    seed = Seed(next((a for a in byn if a.is_default), (byn or accounts)[0]))
    if case.how("search_counterparties") != ABSENT:
        found = [m.counterparty for m in await gw.search_counterparties("", limit=100)]
        usual = [c for c in found if not c.is_new and c.kind in ("legal", "individual_entrepreneur")]
        seed.counterparty = (usual or found or [None])[0]
    if case.how("list_documents") != ABSENT:
        docs = await gw.list_documents(limit=50)
        seed.document_id = docs[0].id if docs else None
    if case.how("list_invoices") != ABSENT:
        bills = await gw.list_invoices("incoming")
        seed.invoice_id = bills[0].id if bills else None
    seed.extra = await required_extra(gw)
    return seed


async def required_extra(gw: Any) -> dict[str, Any]:
    """Обязательные поля платежа, о которых банк говорит сам (например, код назначения): берём первый вариант."""
    ask = getattr(gw, "get_capabilities", None)
    if ask is None:
        return {}
    try:
        caps = await ask()
    except BankError:
        return {}
    extra: dict[str, Any] = {}
    for rule in getattr(caps, "required_fields", None) or []:
        choices = getattr(rule, "choices", None) or []
        name = getattr(rule, "field", "")
        if "payment_order" in (getattr(rule, "documents", None) or []) and choices and name:
            extra[name] = choices[0].code
    return {k: v for k, v in extra.items() if k in PaymentDraftInput.model_fields}


def payment(seed: Seed, amount: str = "10.00", purpose: str = "Оплата по договору за ноябрь 2026") -> PaymentDraftInput:
    assert seed.counterparty is not None
    return PaymentDraftInput(
        from_account_id=seed.account.id,
        counterparty_id=seed.counterparty.id,
        amount=Decimal(amount),
        purpose=purpose,
        **seed.extra,
    )


def reads(case: AdapterCase, seed: Seed) -> dict[str, Callable[[Any], Awaitable[Any]]]:
    """Чтения базового контракта с настоящими аргументами: по ним идут проверки сбоев."""
    a, b = case.today - timedelta(days=90), case.today
    cp = seed.counterparty.id if seed.counterparty else "cp_x"
    calls: dict[str, Callable[[Any], Awaitable[Any]]] = {
        "get_profile": lambda g: g.get_profile(),
        "list_accounts": lambda g: g.list_accounts(),
        "get_balance": lambda g: g.get_balance(seed.account.id),
        "list_transactions": lambda g: g.list_transactions(seed.account.id, a, b),
        "search_counterparties": lambda g: g.search_counterparties("Тест"),
        "get_counterparty": lambda g: g.get_counterparty(cp),
        "list_invoices": lambda g: g.list_invoices("incoming"),
        "list_obligations": lambda g: g.list_obligations(a, b),
        "get_tariffs": lambda g: g.get_tariffs(),
        "get_limits": lambda g: g.get_limits(seed.account.id),
        "get_fx_rates": lambda g: g.get_fx_rates(),
        "get_document": lambda g: g.get_document(seed.document_id or "doc_x"),
        "list_documents": lambda g: g.list_documents(),
    }
    if seed.counterparty is not None:
        calls["precheck_payment"] = lambda g: g.precheck_payment(payment(seed))
    return {name: call for name, call in calls.items() if case.how(name) != ABSENT}


def writes(case: AdapterCase, seed: Seed) -> dict[str, Callable[[Any], Awaitable[Any]]]:
    doc = seed.document_id or "doc_x"
    calls: dict[str, Callable[[Any], Awaitable[Any]]] = {
        "cancel_draft": lambda g: g.cancel_draft(doc, idempotency_key="kit-w-cancel"),
        "update_draft": lambda g: g.update_draft(
            doc, {"amount": "11.00"}, idempotency_key="kit-w-update", expected_fingerprint="f"
        ),
    }
    if seed.counterparty is not None:
        calls["create_payment_draft"] = lambda g: g.create_payment_draft(payment(seed), idempotency_key="kit-w-pay")
    if seed.invoice_id is not None:
        calls["flag_invoice"] = lambda g: g.flag_invoice(
            seed.invoice_id, "suspicious_content", idempotency_key="kit-w-flag"
        )
    return {name: call for name, call in calls.items() if case.how(name) == API}


# Ответы, которые банк присылать не должен: ни один не превращается в данные.
JUNK: dict[str, Callable[[], httpx.Response]] = {
    "html-200": lambda: httpx.Response(200, text="<html>вход</html>"),
    "чужое-тело-200": lambda: httpx.Response(200, json={"unexpected": True}),
    "строка-200": lambda: httpx.Response(200, json="ok"),
    "пусто-200": lambda: httpx.Response(200),
    "html-500": lambda: httpx.Response(500, text="<html>oops</html>"),
    "502": lambda: httpx.Response(502, text="Bad Gateway"),
    "503": lambda: httpx.Response(503, text="Service Unavailable"),
    "404-без-тела": lambda: httpx.Response(404),
    "403-html": lambda: httpx.Response(403, text="<html>forbidden</html>"),
    "429": lambda: httpx.Response(429, text="slow down"),
}


async def refused(coro: Awaitable[Any], *codes: BankErrorCode) -> BankError:
    with pytest.raises(BankError) as err:
        await coro
    assert not codes or err.value.code in codes, err.value
    return err.value


async def failed(coro: Awaitable[Any], wire: Broken, *codes: BankErrorCode) -> BankError | None:
    """Вызов, дошедший до сломанного банка, обязан упасть ошибкой банка; замена, которая в банк не ходит, — нет."""
    try:
        await coro
    except BankError as err:
        assert not codes or err.code in codes, err
        return err
    assert wire.hits == 0, "банк ответил мусором, а переходник принял это за данные"
    return None


def adapter_modules(cls: type) -> Iterator[tuple[str, str]]:
    """Исходники классов переходника: сам модуль и его предки из нашего проекта."""
    for base in cls.__mro__:
        if base in (object,) or not (base.__module__.startswith("apps.agent") or "gateway" in base.__module__):
            continue
        path = inspect.getsourcefile(base)
        if path:
            yield base.__module__, Path(path).read_text(encoding="utf-8")


class AdapterContract:
    """Проверки. Наследник задаёт `case`; всё остальное — одинаково для любого банка."""

    @pytest.fixture
    def case(self) -> AdapterCase:
        raise NotImplementedError("задайте переходник: фикстура case")

    # --- граница -----------------------------------------------------------------------------------------------
    @pytest.mark.contract
    async def test_implements_the_contract(self, case: AdapterCase) -> None:
        gw = case.gateway()
        assert isinstance(gw, BankGateway), [m for m in READ_METHODS | DRAFT_METHODS if not hasattr(gw, m)]
        missing = [m for m in ALL_METHODS if not inspect.iscoroutinefunction(getattr(gw, m, None))]
        assert missing == [], f"нет методов чтения и черновиков: {missing}"

    @pytest.mark.contract
    async def test_takes_the_arguments_of_the_contract(self, case: AdapterCase) -> None:
        gw, wrong = case.gateway(), []
        for proto, names in (
            (BankGateway, READ_METHODS | DRAFT_METHODS),
            (BankGatewayWave2, WAVE2_READ_METHODS),
            (BankGatewayMoney, MONEY_READ_METHODS),
            (BankGatewayCaps, CAPS_READ_METHODS),
        ):
            for name in names:
                have = inspect.signature(getattr(gw, name)).parameters
                if any(p.kind in (p.VAR_KEYWORD, p.VAR_POSITIONAL) for p in have.values()):
                    continue
                wanted = [p for p in inspect.signature(getattr(proto, name)).parameters if p != "self"]
                wrong += [f"{name}: нет {p}" for p in wanted if p not in have]
        assert wrong == []

    @pytest.mark.contract
    @pytest.mark.security
    async def test_has_no_way_to_sign(self, case: AdapterCase) -> None:
        """Неприкосновенное № 1: у переходника, который видит помощник, подписи нет ни под каким именем."""
        public = {n for n in dir(type(case.gateway())) if not n.startswith("_")}
        assert not SIGN_METHODS & public
        assert not [n for n in public if any(part in n.lower() for part in FORBIDDEN_NAME_PARTS)]

    @pytest.mark.contract
    @pytest.mark.security
    async def test_code_does_not_touch_the_signing_module(self, case: AdapterCase) -> None:
        for module, source in adapter_modules(type(case.gateway())):
            for line in source.splitlines():
                if line.lstrip().startswith(("import ", "from ")):
                    assert "signing" not in line and "agent.confirm" not in line, f"{module}: {line.strip()}"
            assert "SigningGateway(" not in source, module

    # --- чтение ------------------------------------------------------------------------------------------------
    @pytest.mark.contract
    async def test_profile_is_the_one_who_logged_in(self, case: AdapterCase) -> None:
        case.need("get_profile")
        profile = await case.gateway().get_profile()
        assert profile.id and profile.name
        assert profile.unp.isdigit() and len(profile.unp) == 9, "УНП — девять цифр"

    @pytest.mark.contract
    async def test_accounts_and_balances_are_exact(self, case: AdapterCase) -> None:
        gw = case.gateway()
        accounts = await gw.list_accounts()
        assert accounts and len({a.id for a in accounts}) == len(accounts)
        assert sum(a.is_default for a in accounts) <= 1
        for acc in accounts:
            bal = await gw.get_balance(acc.id)
            assert bal.account_id == acc.id and bal.currency == acc.currency
            for value in (bal.balance, bal.available, bal.blocked):
                assert isinstance(value, Decimal) and value == value.quantize(Decimal("0.01"))

    @pytest.mark.contract
    async def test_transactions_belong_to_account_and_period(self, case: AdapterCase) -> None:
        case.need("list_transactions")
        seed, gw = await seed_of(case), case.gateway()
        a, b = case.today - timedelta(days=60), case.today
        rows = await gw.list_transactions(seed.account.id, a, b)
        assert all(t.account_id == seed.account.id for t in rows)
        assert all(a <= t.booked_at.astimezone(MINSK).date() <= b for t in rows)
        assert all(t.amount > 0 and t.direction in ("debit", "credit") for t in rows)
        assert all(isinstance(t.booked_at, datetime) and t.booked_at.tzinfo is not None for t in rows)
        assert len(await gw.list_transactions(seed.account.id, a, b, limit=2)) <= 2
        if case.stateful:
            assert await gw.list_transactions(seed.account.id, date(2001, 1, 1), date(2001, 1, 31)) == []

    @pytest.mark.contract
    async def test_transaction_filters_narrow_the_list(self, case: AdapterCase) -> None:
        case.need_state()
        case.need("list_transactions")
        seed, gw = await seed_of(case), case.gateway()
        a, b = case.today - timedelta(days=90), case.today
        rows = await gw.list_transactions(seed.account.id, a, b, limit=500)
        if not rows:
            pytest.skip("в банке нет операций за три месяца")
        for direction in ("debit", "credit"):
            part = await gw.list_transactions(seed.account.id, a, b, direction=direction, limit=500)
            assert {t.id for t in part} == {t.id for t in rows if t.direction == direction}
        middle = sorted(t.amount for t in rows)[len(rows) // 2]
        part = await gw.list_transactions(seed.account.id, a, b, amount_min=middle, limit=500)
        assert part and all(t.amount >= middle for t in part)
        part = await gw.list_transactions(seed.account.id, a, b, amount_max=middle, limit=500)
        assert part and all(t.amount <= middle for t in part)

    @pytest.mark.contract
    async def test_counterparty_is_found_by_its_name(self, case: AdapterCase) -> None:
        case.need("search_counterparties")
        seed, gw = await seed_of(case), case.gateway()
        if seed.counterparty is None:
            pytest.skip("справочник контрагентов пуст")
        cp = seed.counterparty
        assert cp.id and cp.name and cp.iban and cp.bic
        found = await gw.search_counterparties(cp.name)
        assert cp.id in [m.counterparty.id for m in found]
        assert all(0 <= m.score <= 1 for m in found)
        if case.stateful:
            assert await gw.search_counterparties("Йцукенг Фывапролд Ячсмитьбю") == []
        if case.how("get_counterparty") != ABSENT and case.stateful:
            card = await gw.get_counterparty(cp.id)
            assert (card.id, card.name, card.iban) == (cp.id, cp.name, cp.iban)

    @pytest.mark.contract
    async def test_invoices_are_split_by_direction(self, case: AdapterCase) -> None:
        case.need("list_invoices")
        gw = case.gateway()
        for direction in ("incoming", "outgoing"):
            rows = await gw.list_invoices(direction)
            assert all(i.direction == direction and i.amount > 0 for i in rows)
            if not case.stateful:
                continue
            unpaid = await gw.list_invoices(direction, status="unpaid")
            assert all(i.status in ("unpaid", "overdue") for i in unpaid), "просроченный счёт — тоже неоплаченный"
            paid = await gw.list_invoices(direction, status="paid")
            assert all(i.status == "paid" for i in paid)

    @pytest.mark.contract
    async def test_documents_list_and_card_agree(self, case: AdapterCase) -> None:
        case.need("list_documents", "get_document")
        gw = case.gateway()
        docs = await gw.list_documents(limit=20)
        for doc in docs[:5]:
            card = await gw.get_document(doc.id)
            assert (card.id, card.number, card.status) == (doc.id, doc.number, doc.status) or not case.stateful
            assert card.fingerprint, "без отпечатка подписать документ нельзя"
        if docs and case.stateful:
            only = await gw.list_documents(status=docs[0].status)
            assert docs[0].id in [d.id for d in only] and all(d.status is docs[0].status for d in only)

    @pytest.mark.contract
    async def test_reference_data_is_readable(self, case: AdapterCase) -> None:
        seed, gw = await seed_of(case), case.gateway()
        if case.how("get_tariffs") != ABSENT:
            assert all(t.code and t.title for t in await gw.get_tariffs())
        if case.how("get_limits") != ABSENT:
            assert (await gw.get_limits(seed.account.id)).account_id == seed.account.id
        if case.how("get_fx_rates") != ABSENT:
            assert all(r.buy > 0 and r.sell > 0 for r in await gw.get_fx_rates())
        if case.how("list_obligations") != ABSENT:
            rows = await gw.list_obligations(case.today, case.today + timedelta(days=120))
            assert all(o.amount > 0 and o.title for o in rows)

    @pytest.mark.contract
    async def test_second_wave_reads_answer_or_refuse_honestly(self, case: AdapterCase) -> None:
        seed, gw = await seed_of(case), case.gateway()
        a, b = case.today - timedelta(days=60), case.today
        calls: dict[str, Callable[[], Awaitable[Any]]] = {
            name: (lambda n=name: getattr(gw, n)())
            for name in (
                "list_cards", "list_employees", "list_templates", "list_schedules", "list_deposit_offers",
                "list_deposits", "list_credit_offers", "list_loans", "list_card_products", "get_cashback_report",
                "get_savings_report", "list_tariff_plans", "get_spending_trends",
            )
        }  # fmt: skip
        calls["get_acquiring_summary"] = lambda: gw.get_acquiring_summary(a, b)
        calls["get_statement"] = lambda: gw.get_statement(seed.account.id, a, b)
        calls["get_statement_report"] = lambda: gw.get_statement_report(seed.account.id, a, b)
        calls["get_spending_report"] = lambda: gw.get_spending_report(a, b)
        calls["get_monthly_flows"] = lambda: gw.get_monthly_flows(a, b)
        calls["list_transactions_by_category"] = lambda: gw.list_transactions_by_category(seed.account.id, a, b, "rent")
        calls["list_documents_by_type"] = lambda: gw.list_documents_by_type("payment_order")
        for name, call in calls.items():
            if case.how(name) == ABSENT:
                assert (await refused(call(), E.BANK_UNAVAILABLE)).details.get("reason") == NOT_IN_API, name
                continue
            try:
                got = await call()
            except BankError as err:
                assert err.code in (E.NOT_FOUND, E.BANK_UNAVAILABLE), f"{name}: {err}"
                assert err.details.get("reason") != "bad_body", f"{name}: ответ банка не разобран"
                continue
            rows = got if isinstance(got, list) else [got]
            assert all(isinstance(x, BaseModel) for x in rows), name

    @pytest.mark.contract
    async def test_statement_adds_up(self, case: AdapterCase) -> None:
        """Остаток на начало + поступления − списания = остаток на конец: выписка сходится до копейки."""
        case.need("get_statement", "list_transactions")
        seed, gw = await seed_of(case), case.gateway()
        st = await gw.get_statement(seed.account.id, case.today - timedelta(days=60), case.today)
        if not case.stateful and case.how("get_statement") == API:
            pytest.skip("образец собирает числа по описанию — сходиться им не обязательно")
        assert st.opening_balance + st.turnover_credit - st.turnover_debit == st.closing_balance
        assert st.turnover_debit == sum((t.amount for t in st.transactions if t.direction == "debit"), Z)
        assert st.turnover_credit == sum((t.amount for t in st.transactions if t.direction == "credit"), Z)

    @pytest.mark.contract
    async def test_what_the_api_lacks_is_refused_and_nothing_is_sent(self, case: AdapterCase) -> None:
        absent = [m for m in ALL_METHODS if case.how(m) == ABSENT]
        if not absent:
            pytest.skip("в API банка есть всё")
        for name in absent:
            wire = Recorder(case.transport())
            gw = case.gateway(wire)
            params = inspect.signature(getattr(gw, name)).parameters
            args = {p.name: None for p in params.values() if p.kind is p.KEYWORD_ONLY}
            given = [None for p in params.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
            err = await refused(getattr(gw, name)(*given, **args), E.BANK_UNAVAILABLE)
            assert err.details.get("reason") == NOT_IN_API and not wire.seen, name

    # --- отказы ------------------------------------------------------------------------------------------------
    @pytest.mark.contract
    @pytest.mark.security
    async def test_unknown_objects_are_not_found(self, case: AdapterCase) -> None:
        case.need_state()
        gw = case.gateway()
        for name in ("get_balance", "get_counterparty", "get_document"):
            if case.how(name) != ABSENT:
                await refused(getattr(gw, name)("no_such_object"), *CLOSED)

    @pytest.mark.contract
    @pytest.mark.security
    @pytest.mark.parametrize("odd", ODD_IDS)
    async def test_identifier_never_becomes_another_address(self, case: AdapterCase, odd: str) -> None:
        """Идентификатор от модели — данные: он не добавляет сегментов, параметров и не поднимается выше по адресу."""
        wire = Recorder(case.transport())
        gw = case.gateway(wire)
        for name in ("get_balance", "get_counterparty", "get_document"):
            if case.how(name) == API:
                await refused(getattr(gw, name)(odd))
        if case.how("cancel_draft") == API:
            await refused(gw.cancel_draft(odd, idempotency_key="kit-odd"))
        for request in wire.seen:
            raw = request.url.raw_path.decode("ascii")
            path = raw.split("?", 1)[0].lower()
            assert "/../" not in path and not path.endswith(("/..", "/sign", "/confirm")), raw
            assert "#" not in raw and "y=1" not in raw.split("?", 1)[-1] if "?" in raw else "#" not in raw, raw

    @pytest.mark.contract
    @pytest.mark.security
    async def test_foreign_data_is_invisible(self, case: AdapterCase) -> None:
        case.need_state()
        if case.other_token is None:
            pytest.skip("второго клиента нет: чужое проверить не на ком")
        seed, other = await seed_of(case), case.gateway(token=case.other_token)
        assert seed.account.id not in [a.id for a in await other.list_accounts()]
        await refused(other.get_balance(seed.account.id), *CLOSED)
        if seed.document_id and case.how("get_document") != ABSENT:
            await refused(other.get_document(seed.document_id), *CLOSED)
            if case.how("cancel_draft") == API:
                await refused(other.cancel_draft(seed.document_id, idempotency_key="kit-foreign"), *CLOSED)

    @pytest.mark.contract
    @pytest.mark.security
    async def test_wrong_pass_opens_nothing(self, case: AdapterCase) -> None:
        case.need_state()
        await refused(case.gateway(token="wrong-pass").list_accounts(), E.ACCESS_DENIED)

    @pytest.mark.contract
    @pytest.mark.security
    async def test_signing_pass_cannot_read_accounts(self, case: AdapterCase) -> None:
        case.need_state()
        if case.sign_token is None:
            pytest.skip("у банка один пропуск: прав «подпись» отдельно нет")
        await refused(case.gateway(token=case.sign_token).list_accounts(), E.ACCESS_DENIED)

    # --- сбои провода ------------------------------------------------------------------------------------------
    @pytest.mark.contract
    async def test_read_timeout_and_lost_connection_mean_unavailable(self, case: AdapterCase) -> None:
        seed = await seed_of(case)
        for error in (httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ConnectError, httpx.RemoteProtocolError):
            for name, call in reads(case, seed).items():
                wire = Broken(case.transport(), error=error)
                err = await failed(call(case.gateway(wire)), wire, E.BANK_UNAVAILABLE)
                assert err is None or err.retryable, name

    @pytest.mark.contract
    async def test_write_timeout_means_status_unknown(self, case: AdapterCase) -> None:
        """Запись без ответа: документ мог создаться. «Не вышло» здесь — неправда, повторять вслепую нельзя."""
        seed = await seed_of(case)
        for name, call in writes(case, seed).items():
            wire = Broken(case.transport(), error=httpx.ReadTimeout, writes=True)
            err = await refused(call(case.gateway(wire)), E.STATUS_UNKNOWN)
            assert wire.hits >= 1 and not err.retryable, name

    @pytest.mark.contract
    @pytest.mark.parametrize("junk", sorted(JUNK))
    async def test_junk_never_becomes_data(self, case: AdapterCase, junk: str) -> None:
        seed = await seed_of(case)
        for call in [*reads(case, seed).values(), *writes(case, seed).values()]:
            wire = Broken(case.transport(), reply=JUNK[junk])
            await failed(call(case.gateway(wire)), wire)

    @pytest.mark.contract
    @pytest.mark.security
    async def test_pass_travels_only_in_headers(self, case: AdapterCase) -> None:
        wire = Recorder(case.transport())
        gw = case.gateway(wire)
        await gw.list_accounts()
        await gw.get_balance((await gw.list_accounts())[0].id)
        assert wire.seen
        for request in wire.seen:
            assert case.token not in str(request.url) and case.token.encode() not in request.content
            assert any(case.token in v for v in request.headers.values())

    # --- черновики ---------------------------------------------------------------------------------------------
    @pytest.mark.contract
    async def test_precheck_adds_up_and_creates_nothing(self, case: AdapterCase) -> None:
        case.need("precheck_payment", "search_counterparties")
        seed, gw = await seed_of(case), case.gateway()
        if seed.counterparty is None:
            pytest.skip("справочник контрагентов пуст")
        before = [d.id for d in await gw.list_documents(limit=200)] if case.how("list_documents") != ABSENT else []
        pre = await gw.precheck_payment(payment(seed, "25.00"))
        if case.stateful:
            assert pre.total_debit == Decimal("25.00") + pre.fee
            assert pre.available_after == pre.available - pre.total_debit
            big = await gw.precheck_payment(payment(seed, "99999999.00"))
            assert big.shortfall > 0 and big.shortfall == big.total_debit - big.available
        after = [d.id for d in await gw.list_documents(limit=200)] if case.how("list_documents") != ABSENT else []
        assert after == before

    @pytest.mark.contract
    @pytest.mark.security
    async def test_payment_draft_waits_for_the_human_and_moves_no_money(self, case: AdapterCase) -> None:
        case.need("create_payment_draft", "search_counterparties")
        seed, gw = await seed_of(case), case.gateway()
        before = await gw.get_balance(seed.account.id)
        doc = await gw.create_payment_draft(payment(seed, "12.34"), idempotency_key="kit-draft-1")
        assert doc.id and doc.number and doc.fingerprint
        if not case.stateful:
            return
        assert doc.status in (DocStatus.DRAFT, DocStatus.AWAITING_SIGNATURE)
        assert doc.amount == Decimal("12.34"), "сумма дошла до банка и обратно до копейки"
        after = await gw.get_balance(seed.account.id)
        assert (after.balance, after.available) == (before.balance, before.available)
        assert (await gw.get_document(doc.id)).status is doc.status

    @pytest.mark.contract
    async def test_field_the_bank_requires_is_sent_and_never_made_up(self, case: AdapterCase) -> None:
        """Банк требует от платежа своё поле (код назначения): переходник его доносит, а сам за человека не
        подставляет — без поля банк отказывает, и черновика не появляется."""
        case.need_state()
        case.need("get_capabilities", "create_payment_draft", "search_counterparties", "list_documents")
        seed, gw = await seed_of(case), case.gateway()
        if not seed.extra:
            pytest.skip("банк не требует от платежа ничего сверх обычного")
        for name, value in seed.extra.items():
            bare = payment(seed, "14.00", "Оплата 14").model_copy(update={name: None})
            with pytest.raises(BankError) as err:
                await gw.create_payment_draft(bare, idempotency_key=f"kit-required-{name}")
            assert err.value.code is E.INVALID_REQUISITES and err.value.field == name
            if case.how("list_documents") == API:
                assert await gw.list_documents(idempotency_key=f"kit-required-{name}") == []
            doc = await gw.create_payment_draft(payment(seed, "14.00"), idempotency_key=f"kit-given-{name}")
            assert doc.fields is not None and getattr(doc.fields, name) == value

    @pytest.mark.contract
    @pytest.mark.parametrize("amount", ["0.01", "0.10", "1234.56", "999.90"])
    async def test_money_keeps_every_kopeck(self, case: AdapterCase, amount: str) -> None:
        case.need_state()
        case.need("create_payment_draft", "search_counterparties")
        seed = await seed_of(case)
        draft = payment(seed, amount, f"Проверка суммы {amount} по договору")
        doc = await case.gateway().create_payment_draft(draft, idempotency_key=f"kit-money-{amount}")
        assert doc.amount == Decimal(amount)

    @pytest.mark.contract
    async def test_same_key_makes_one_document(self, case: AdapterCase) -> None:
        case.need_state()
        case.need("create_payment_draft", "search_counterparties")
        case.gap("idempotency", "ключа идемпотентности в API банка нет")
        seed, gw = await seed_of(case), case.gateway()
        draft = payment(seed, "13.00", "Повтор с тем же ключом")
        first = await gw.create_payment_draft(draft, idempotency_key="kit-idem-1")
        again = await gw.create_payment_draft(draft, idempotency_key="kit-idem-1")
        assert again.id == first.id
        changed = draft.model_copy(update={"amount": Decimal("14.00")})
        await refused(
            gw.create_payment_draft(changed, idempotency_key="kit-idem-1"), E.ALREADY_PROCESSED, E.DUPLICATE_SUSPECTED
        )

    @pytest.mark.contract
    async def test_lost_draft_is_found_by_its_key(self, case: AdapterCase) -> None:
        case.need_state()
        case.need("create_payment_draft", "search_counterparties", "list_documents")
        case.gap("idempotency", "ключа идемпотентности в API банка нет")
        case.gap("find_by_key", "искать документ по ключу API банка не умеет")
        seed, gw = await seed_of(case), case.gateway()
        doc = await gw.create_payment_draft(payment(seed, "15.00", "Поиск по ключу"), idempotency_key="kit-find-1")
        assert [d.id for d in await gw.list_documents(idempotency_key="kit-find-1")] == [doc.id]
        assert await gw.list_documents(idempotency_key="kit-find-nothing") == []

    @pytest.mark.contract
    async def test_write_carries_key_and_trace(self, case: AdapterCase) -> None:
        case.need("create_payment_draft", "search_counterparties")
        case.gap("idempotency", "ключа идемпотентности в API банка нет")
        seed, wire = await seed_of(case), Recorder(case.transport())
        gw = case.gateway(wire)
        await gw.create_payment_draft(payment(seed, "16.00", "Ключ и след"), idempotency_key="kit-key-1")
        post = next(r for r in wire.seen if r.method == "POST")
        assert "kit-key-1" in list(post.headers.values()) or b"kit-key-1" in post.content

    @pytest.mark.contract
    @pytest.mark.security
    async def test_edit_changes_the_fingerprint_and_stale_edit_fails(self, case: AdapterCase) -> None:
        case.need_state()
        case.need("create_payment_draft", "update_draft", "search_counterparties")
        seed, gw = await seed_of(case), case.gateway()
        doc = await gw.create_payment_draft(payment(seed, "17.00", "Правка черновика"), idempotency_key="kit-edit-1")
        new = await gw.update_draft(
            doc.id, {"amount": "18.00"}, idempotency_key="kit-edit-2", expected_fingerprint=doc.fingerprint
        )
        assert new.fingerprint != doc.fingerprint and new.amount == Decimal("18.00")
        case.gap("stale_edit", "сверить отпечаток при правке API банка не умеет")
        await refused(
            gw.update_draft(
                doc.id, {"amount": "19.00"}, idempotency_key="kit-edit-3", expected_fingerprint=doc.fingerprint
            ),
            E.ALREADY_PROCESSED,
        )

    @pytest.mark.contract
    async def test_cancelled_draft_stays_cancelled(self, case: AdapterCase) -> None:
        case.need_state()
        case.need("create_payment_draft", "cancel_draft", "search_counterparties")
        seed, gw = await seed_of(case), case.gateway()
        doc = await gw.create_payment_draft(payment(seed, "20.00", "Отмена"), idempotency_key="kit-cancel-1")
        assert (await gw.cancel_draft(doc.id, idempotency_key="kit-cancel-2")).status is DocStatus.CANCELLED
        await refused(gw.cancel_draft(doc.id, idempotency_key="kit-cancel-3"), E.ALREADY_PROCESSED)
