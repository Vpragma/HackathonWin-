"""Операции чтения второй волны: 3, 4, 5, 8, 22, 26, 29. Числа сверяются в Decimal с данными банка."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from pydantic import ValidationError

from apps.agent.tools.wave2.tests.conftest import Harness

D = Decimal
TODAY = date(2026, 11, 25)
pytestmark = pytest.mark.e2e


def raw(h: Harness, result, label_part: str) -> Decimal:
    return D(h.fact(result, label_part).raw)


# --- 3 прогноз остатка ---------------------------------------------------------------------------------------
async def waiting_sum(h: Harness) -> Decimal:
    """Документы, которые ждут подписи: деньги ещё на счёте, но уже обещаны (круг проверяющих 3, А31)."""
    docs = [d for d in await h.inner.list_documents(limit=100) if d.status.value in ("DRAFT", "AWAITING_SIGNATURE")]
    return sum((d.total_debit for d in docs if d.payer is None or d.payer.account_id == "acc_main_byn"), D("0"))


async def test_forecast_matches_bank_data(h: Harness) -> None:
    r = await h.run("forecast_balance", period="до конца месяца")
    assert r.status == "ok"
    until = date(2026, 11, 30)
    bal = await h.inner.get_balance("acc_main_byn")
    incoming = await h.inner.list_invoices("incoming", status="unpaid")
    outgoing = await h.inner.list_invoices("outgoing", status="unpaid")
    to_pay = sum((i.amount for i in incoming if i.due_date <= until), D("0"))
    income = sum((i.amount for i in outgoing if TODAY <= i.due_date <= until), D("0"))
    acq = await h.inner.get_acquiring_summary(TODAY - timedelta(days=14), TODAY)
    per_day = (acq.net_total / 14).quantize(D("0.01"))
    pending = await waiting_sum(h)
    expected = bal.available + income + per_day * 5 - to_pay - pending
    assert raw(h, r, "Останется по прогнозу") == expected and raw(h, r, "ждут подписи") == pending > 0
    assert raw(h, r, "Ожидаемые поступления по эквайрингу") == per_day * 5 > 0
    assert h.fact(r, "Прогноз на дату").raw == "2026-11-30"
    assert any("эквайринг" in line for line in r.summary_lines)  # прямо сказано, как учтены поступления
    f = h.fact(r, "Останется по прогнозу")
    assert f.source == "calc" and len(f.derived_from) == 7


async def test_forecast_until_today_and_friday(h: Harness) -> None:
    r = await h.run("forecast_balance", until=TODAY.isoformat())
    overdue = sum((i.amount for i in await h.inner.list_invoices("incoming", status="unpaid")
                   if i.due_date <= TODAY), D("0"))  # fmt: skip
    # на сегодня эквайринга ещё не ждём; ждущее подписи вычтено
    assert raw(h, r, "Останется по прогнозу") == D("4870.40") - overdue - await waiting_sum(h)
    r = await h.run("forecast_balance", period="до пятницы")
    assert h.fact(r, "Прогноз на дату").raw == "2026-11-27"
    # счета до пятницы — 3 484,90; доступно 4 870,40
    assert raw(h, r, "Входящие счета к оплате") == D("3484.90")


async def test_forecast_foreign_account_is_not_found(h: Harness) -> None:
    r = await h.run("forecast_balance", account_id="acc_second_byn")
    assert r.status == "error" and r.error is not None


async def test_forecast_counts_schedule(h: Harness) -> None:
    r = await h.run("forecast_balance", until="2026-12-10")
    assert raw(h, r, "Платежи по расписанию") == D("800.00")  # аренда 07.12 по расписанию


# --- 4 аналитика -------------------------------------------------------------------------------------------
async def test_analytics_rent_for_quarter(hh: Harness) -> None:
    r = await hh.run("analyze_cashflow", period="за квартал", category="rent")
    acc = "acc_main_byn" if hh.name == "bank_a" else "acc_byn"
    rows = await hh.inner.list_transactions_by_category(acc, date(2026, 10, 1), TODAY, "rent")
    expected = sum((t.amount for t in rows if t.direction == "debit"), D("0"))
    assert expected > 0 and raw(hh, r, "Сумма по категории") == expected
    assert "01.10.2026" in r.assumptions[0].text and "25.11.2026" in r.assumptions[0].text


async def test_analytics_totals_equal_statement_turnovers(h: Harness) -> None:
    r = await h.run("analyze_cashflow", period="в прошлом месяце", direction="both")
    st = await h.inner.get_statement("acc_main_byn", date(2026, 10, 1), date(2026, 10, 31))
    assert raw(h, r, "Списания за период") == st.turnover_debit
    assert raw(h, r, "Поступления за период") == st.turnover_credit
    net = h.fact(r, "Разница поступлений")
    assert D(net.raw) == st.turnover_credit - st.turnover_debit and net.formula


async def test_analytics_empty_period_and_bad_category(h: Harness) -> None:
    r = await h.run("analyze_cashflow", date_from="2027-01-01", date_to="2027-01-31")
    assert r.status == "ok" and raw(h, r, "Потрачено") == 0 and h.fact(r, "Операций").raw == "0"
    with pytest.raises(ValidationError):
        await h.run("analyze_cashflow", category="meteor")


# --- 5 выписка файлом ---------------------------------------------------------------------------------------
async def test_export_statement_xlsx(h: Harness) -> None:
    r = await h.run("export_statement", period="за ноябрь")
    assert r.status == "ok"
    name = h.fact(r, "Файл выписки").value
    path = h.data_dir / "agent" / "exports" / name
    assert path.is_file()
    st = await h.inner.get_statement("acc_main_byn", date(2026, 11, 1), TODAY)
    ws = load_workbook(path).active
    values = [row for row in ws.iter_rows(values_only=True)]
    flat = [c for row in values for c in row if c is not None]
    assert st.closing_balance in [D(str(c)) for c in flat if isinstance(c, int | float | Decimal)]
    assert raw(h, r, "Остаток на конец") == st.closing_balance == D("4870.40")
    assert raw(h, r, "Остаток на начало") == st.opening_balance
    assert h.fact(r, "Операций").raw == str(len(st.transactions))
    assert not any("sk-ant" in str(c) for c in flat)


async def test_export_statement_empty_period(h: Harness) -> None:
    r = await h.run("export_statement", date_from="2027-02-01", date_to="2027-02-02")
    assert r.status == "ok" and h.fact(r, "Операций").raw == "0"
    assert raw(h, r, "Остаток на начало") == raw(h, r, "Остаток на конец") == D("4870.40")


async def test_export_statement_foreign_account(h: Harness) -> None:
    r = await h.run("export_statement", account_id="acc_second_byn")
    assert r.status == "error"


# --- 8 сверка расчётов ---------------------------------------------------------------------------------------
async def test_reconcile_supplier(h: Harness) -> None:
    r = await h.run("reconcile_counterparty", counterparty_id="cp_belmebeltorg")
    invoices = await h.inner.list_invoices("incoming", counterparty_id="cp_belmebeltorg")
    invoiced = sum((i.amount for i in invoices if date(2026, 1, 1) <= i.issued_at <= TODAY), D("0"))
    assert raw(h, r, "Выставлено") == invoiced
    assert raw(h, r, "Разница") == raw(h, r, "Выставлено") - raw(h, r, "Оплачено") == D("1250.00")
    assert r.data_for_model["role"] == "supplier"


async def test_reconcile_customer(h: Harness) -> None:
    r = await h.run("reconcile_counterparty", counterparty_id="cp_ofis_master")
    assert r.data_for_model["role"] == "customer" and raw(h, r, "Разница") == D("2400.00")


async def test_reconcile_ambiguous_name_asks(h: Harness) -> None:
    r = await h.run("reconcile_counterparty", counterparty_id="Стройдрев")
    assert r.status == "clarification" and r.clarification is not None
    ids = {o.payload["counterparty_id"] for o in r.clarification.options}
    assert ids == {"cp_stroydrev", "cp_stroydrevprom"}


# --- 22 кто мне должен ---------------------------------------------------------------------------------------
async def test_debtors(h: Harness) -> None:
    r = await h.run("list_debtors")
    assert h.fact(r, "Неоплаченных").raw == "3"
    assert raw(h, r, "Всего вам должны") == D("6410.00") and raw(h, r, "Из них просрочено") == D("3260.00")
    assert any("просрочен" in line for line in r.summary_lines)


async def test_debtors_overdue_only(h: Harness) -> None:
    r = await h.run("list_debtors", overdue_only=True)
    assert h.fact(r, "Неоплаченных").raw == "2" and raw(h, r, "Всего вам должны") == D("3260.00")


async def test_debtors_period_without_invoices(hh: Harness) -> None:
    """За этот период счетов не выставляли: показываем всех должников и прямо говорим об этом (карта c1)."""
    everyone = await hh.run("list_debtors")
    r = await hh.run("list_debtors", date_from="2027-01-01", date_to="2027-01-31")
    count = hh.fact(everyone, "Неоплаченных").raw
    assert r.status == "ok" and hh.fact(r, "Неоплаченных").raw == count
    assert count == "0" or any("01.01.2027" in a.text and "31.01.2027" in a.text for a in r.assumptions)


# --- 26 эквайринг ----------------------------------------------------------------------------------------------
async def test_acquiring_week(hh: Harness) -> None:
    r = await hh.run("get_acquiring_income")
    s = await hh.inner.get_acquiring_summary(TODAY - timedelta(days=6), TODAY)
    assert raw(hh, r, "Продажи") == s.total and raw(hh, r, "Комиссия эквайринга") == s.fee_total
    assert raw(hh, r, "Зачислено") == raw(hh, r, "Продажи") - raw(hh, r, "Комиссия эквайринга")


async def test_acquiring_yesterday(h: Harness) -> None:
    r = await h.run("get_acquiring_income", period="вчера")
    s = await h.inner.get_acquiring_summary(TODAY - timedelta(days=1), TODAY - timedelta(days=1))
    assert raw(h, r, "Продажи") == s.total and s.count > 0


async def test_acquiring_future_period_is_empty(h: Harness) -> None:
    r = await h.run("get_acquiring_income", date_from="2027-01-10", date_to="2027-01-11")
    assert raw(h, r, "Продажи") == 0 and any("нет" in line for line in r.summary_lines)


# --- 29 тарифы и лимиты --------------------------------------------------------------------------------------
async def test_tariff_other_bank(h: Harness) -> None:
    r = await h.run("get_tariffs_and_limits", topic="Сколько стоит платёж в другой банк?")
    assert "Платёж в другой банк" in r.brief and "1,20" in r.brief.replace("\u00a0", " ")
    assert h.fact(r, "Лимит").raw == "20000.00"


async def test_tariff_certificate_without_limits(h: Harness) -> None:
    r = await h.run("get_tariffs_and_limits", topic="сколько стоит справка", include_limits=False)
    assert "Справка" in r.brief and all("Лимит" not in h.facts.by_id(i).label for i in r.fact_ids)


async def test_tariffs_all_when_topic_unknown(hh: Harness) -> None:
    r = await hh.run("get_tariffs_and_limits", topic="что-то непонятное")
    tariffs = await hh.inner.get_tariffs()
    assert len([i for i in r.fact_ids if "Комиссия" in hh.facts.by_id(i).label]) == len(tariffs)


def test_phrases_three_per_operation() -> None:
    from apps.agent.tools.wave2 import OPERATIONS
    from apps.agent.tools.wave2.phrases import PHRASES

    assert set(PHRASES) == {op.name for op in OPERATIONS}
    assert all(len(v) == 3 and all(v) for v in PHRASES.values())


@pytest.mark.security
def test_wave2_operations_are_read_or_draft_only() -> None:
    import ast
    from pathlib import Path

    from apps.agent.tools.registry import Registry
    from apps.agent.tools.wave2 import OPERATIONS, register_all
    from apps.common.operations import RiskClass

    reg = Registry()
    register_all(reg)  # регистрация сама отвергает класс, кроме READ и DRAFT, и имена с sign/confirm…
    assert {op.risk for op in OPERATIONS} <= {RiskClass.READ, RiskClass.DRAFT}
    root = Path(__file__).resolve().parents[1]
    for path in list(root.glob("*.py")) + list((root.parents[1] / "gateway" / "wave2").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            for name in names:
                assert "confirm" not in name and "SigningGateway" not in name and "signing" not in name, (path, name)


async def test_reads_fill_view(h: Harness) -> None:
    """AgentResponse.view: главное число и строки таблицы — ссылками на факты этого ответа."""
    for op, args in (("forecast_balance", {}), ("analyze_cashflow", {"period": "в прошлом месяце"}),
                     ("export_statement", {}), ("reconcile_counterparty", {"counterparty_id": "cp_belmebeltorg"}),
                     ("list_debtors", {}), ("get_acquiring_income", {}), ("get_tariffs_and_limits", {})):  # fmt: skip
        r = await h.run(op, **args)
        view = r.view  # type: ignore[attr-defined]
        assert view.headline_fact_id in r.fact_ids, op
        assert view.headline_label and all(f in r.fact_ids for f in view.table_fact_ids), op
        assert view.total_fact_id is None or view.total_fact_id in r.fact_ids, op
    r = await h.run("export_statement", period="за ноябрь")
    assert r.view.file_name and r.view.period_text == "01.11.2026–25.11.2026"  # type: ignore[attr-defined]


async def test_analytics_spending_answer_layout(h: Harness) -> None:
    """Разбор живого показа: итог одним числом первой строкой, по категории на строку, без нулей и поступлений."""
    r = await h.run("analyze_cashflow", period="в последнем месяце")
    first = r.summary_lines[0].replace("\u00a0", " ")
    assert first.startswith("С 27.10.2026 по 25.11.2026 потрачено ") and first.endswith(" BYN.")
    assert not any(line.replace("\u00a0", " ").endswith("— 0,00 BYN") for line in r.summary_lines)
    assert not any("поступил" in line.lower() for line in r.summary_lines)
    assert all(line[0].isupper() for line in r.summary_lines[1:])
    total = h.fact(r, "Потрачено")
    assert r.view.headline_fact_id == total.id  # type: ignore[attr-defined]


@pytest.mark.parametrize("period", ["в ноябре", "в октябре", "за полгода", "в последнем месяце"])
async def test_spent_is_the_same_number_as_on_the_home_screen(h: Harness, period: str) -> None:
    """Круг проверяющих 2: ответ «потрачено 9 734,74», а главная и аналитика — 6 784,74: личный доход считался тратой.
    Одно слово — одно число: то же, что в отчёте о тратах; строки ответа сходятся с итогом."""
    r = await h.run("analyze_cashflow", period=period)
    view = r.view  # type: ignore[attr-defined]
    total = raw(h, r, "Потрачено")
    d1, d2 = (date(int(x[6:]), int(x[3:5]), int(x[:2])) for x in view.period_text.split("–"))
    rows = await h.inner.list_transactions("acc_main_byn", d1, d2, limit=1000)
    mine = sum((x.amount for x in rows if x.direction == "debit" and x.spending != "transfer"), D("0"))
    assert total == mine > 0, (period, total, mine)
    by_id = {f.id: f for f in h.facts.facts}
    assert sum((D(by_id[i].raw) for i in view.table_fact_ids), D("0")) == total
    assert "Личный доход" not in " ".join(r.summary_lines)


async def test_forecast_is_not_counted_further_than_a_year(h: Harness) -> None:
    """«Хватит ли денег до конца 2030 года?» — прогноз считается не дальше года, и об этом сказано прямо."""
    r = await h.run("forecast_balance", period="Хватит ли денег до конца 2030 года?")
    assert r.status == "ok"
    assert h.fact(r, "Прогноз на дату").raw == (TODAY + timedelta(days=366)).isoformat()
    assert any("Дальше года прогноз не считаю" in a.text for a in r.assumptions)
    near = await h.run("forecast_balance", period="до конца месяца")
    assert not any("Дальше года" in a.text for a in near.assumptions)


async def test_not_found_says_where_it_looked(h: Harness) -> None:
    """Назван тот, кого в справочнике нет (круг 4): вопрос «не нашёл …, с кем?» — и в нём сказано, где искал."""
    r = await h.run("reconcile_counterparty", counterparty_id="Несуществующий Завод", period="за год")
    assert r.status == "clarification" and r.clarification.question.startswith("Не нашёл «Несуществующий Завод»")
    assert "справочнике контрагентов" in r.clarification.reason
