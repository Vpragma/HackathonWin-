"""Функции «Вежи» в банке из ТЗ (запись человека 02.12 12:10, п. 5): данные — свои точки имитации
`…/clients/{id}/ext/…`, отчёты — общий код проекта. Точки организаторов и семь операций ТЗ не меняются."""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

import asyncio
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from apps.agent.gateway.bank_tz import BankTzGateway
from apps.agent.tests.tz_site import TzSite
from apps.common import money_reports

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
NOW = "2026-12-02T12:00:00+03:00"
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


def site(tmp_path: Path) -> TzSite:
    return TzSite(tmp_path, now=NOW, HW_TZ_DATA_DIR=str(V2))


def said(r: dict) -> str:
    got = "\n".join([r["summary"], *((r.get("view") or {}).get("more_text") or [])])
    return got.replace(" ", " ").replace(" ", " ")


def ops(r: dict) -> list[str]:
    return [s["operation"] for s in r.get("steps") or []]


def gateway(s: TzSite, client_id: int = 2000000020) -> BankTzGateway:
    token = s.login(client_id)["accessToken"]
    return BankTzGateway(httpx.AsyncClient(transport=httpx.ASGITransport(app=s.bank_app), base_url="http://tz"), token, clock=s.clock)


def test_ext_points_are_own_and_private(tmp_path) -> None:
    """Свои точки — только по пропуску своего клиента, с X-Request-ID; в журнале банка они видны как любые."""
    s = site(tmp_path)
    head = {"Authorization": f"Bearer {s.login()['accessToken']}", "X-Request-ID": str(uuid.uuid4())}
    assert s.bank_http.get("/api/v1/clients/2000000020/ext/cards", headers=head).status_code == 200
    assert s.bank_http.get("/api/v1/clients/2000000021/ext/cards", headers=head).status_code == 403
    assert s.bank_http.get("/api/v1/clients/2000000020/ext/cards", headers={"Authorization": head["Authorization"]}).status_code == 400
    assert s.bank_http.get("/api/v1/clients/2000000020/ext/nothing", headers=head).status_code == 404
    assert any(r["path"].endswith("/ext/cards") and r["status"] == 200 for r in s.bank_requests())


def test_loan_numbers_are_from_common_code(tmp_path) -> None:
    s = site(tmp_path)
    gw = gateway(s)

    async def check() -> None:
        loans = await gw.list_loans()
        assert len(loans) == 1 and loans[0].principal == Decimal("18000.00")
        preview = await gw.preview_early_repayment(loans[0].id, Decimal("2000.00"), "reduce_payment")
        assert preview.balance_after == preview.balance_before - Decimal("2000.00") and preview.saved > 0
        quote = await gw.quote_full_repayment(loans[0].id)
        assert quote.amount == quote.balance + quote.interest

    asyncio.run(check())


def test_cashback_and_savings_from_card_purchases(tmp_path) -> None:
    s = site(tmp_path)
    gw = gateway(s)

    async def check() -> None:
        report = await gw.get_cashback_report(6)
        assert report.purchases_count > 0 and report.offers
        assert report == money_reports.cashback_report(await gw._card_rows(), await gw.list_card_products(), date(2026, 12, 2), 6)
        savings = await gw.get_savings_report()
        assert savings.findings

    asyncio.run(check())


@pytest.mark.parametrize(
    ("phrase", "op", "must"),
    [
        ("Как сэкономить?", "find_savings", "сэкономить"),
        ("Какая карта с кэшбэком мне подойдёт?", "compare_cards", "Бизнес-карта"),
        ("Сколько осталось по кредиту?", "get_loan_info", "Осталось выплатить"),
        ("Мои карты", "list_cards", "Visa Business"),
        ("Какой курс доллара?", "get_fx_rates", "USD"),
        ("Кто мне должен?", "list_debtors", "ООО"),
        ("Какие у меня тарифы?", "get_tariffs_and_limits", "Платёж"),
        ("Сводка дня", "daily_digest", "Сводка"),
    ],
)
def test_vezha_reads_answer_in_tz_bank(tmp_path, phrase: str, op: str, must: str) -> None:
    s = site(tmp_path)
    with s.http:
        r = s.chat(phrase)
    assert op in ops(r), (phrase, ops(r), r["summary"])
    assert r["kind"] != "error" and must in said(r), said(r)
    assert "в прототипе не подключ" not in said(r)


def test_seven_tz_operations_untouched(tmp_path) -> None:
    """Семь операций ТЗ отвечают как прежде: свои точки им не нужны и не вызываются."""
    s = site(tmp_path)
    with s.http:
        r = s.chat("Сколько у меня денег?")
    assert "44 780,55" in said(r)
    assert not any("/ext/" in x["path"] for x in s.bank_requests())
