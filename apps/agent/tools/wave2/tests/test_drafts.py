"""Черновики второй волны: 7, 13–17, 19, 23–25, 27, 28, 30, 31. На каждую операцию — обычный случай (документ
нужного типа создан один раз, повтор хода не создаёт второй, подтверждение — по правилу банка), ошибка или
неоднозначность и граничный случай. Деньги сверяются в Decimal."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from apps.agent.tools.wave2.tests.conftest import Harness
from apps.mockbank.requisites import make_iban, next_unp

D = Decimal
pytestmark = pytest.mark.e2e


async def once(h: Harness, op: str, doc_type: str, confirmation: str, **args: Any):
    """Операция создаёт документ; повтор в том же ходе возвращает тот же документ, второго нет."""
    r1 = await h.run(op, **args)
    assert r1.status == "ok", r1.error.what if r1.error else r1.brief
    assert r1.document is not None and r1.document.type == doc_type
    assert r1.document.confirmation == confirmation
    r2 = await h.run(op, **args)
    assert r2.document is not None and r2.document.id == r1.document.id
    docs = await h.inner.list_documents_by_type(doc_type, limit=500)
    assert [d.id for d in docs].count(r1.document.id) == 1
    assert r1.summary_key == "confirmation_required"
    return r1


def core(h: Harness):
    return h.service.app.state.core


# --- 7 новый контрагент -------------------------------------------------------------------------------------
def said(h: Harness, text: str) -> None:
    """Реплика человека этого хода: реквизиты нового контрагента операция берёт только из его слов."""
    h.session.message = text
    h.session.human_messages = [text]


async def test_new_counterparty(h: Harness) -> None:
    iban = make_iban("XZOR", "3012", "0000000000004242")
    unp = next_unp("99355900")
    said(h, f"Добавь поставщика ООО «Северный лес», УНП {unp}, счёт {iban[:4]} {iban[4:8]} {iban[8:]}, БИК XZORBY2X")
    r = await once(h, "create_counterparty", "counterparty_card", "button", name="ООО «Северный лес»", iban=iban,
                   unp=unp, bic="XZORBY2X")  # fmt: skip
    assert r.document.payee is not None and r.document.payee.iban == iban


@pytest.mark.security
async def test_new_counterparty_requisites_only_from_human(h: Harness) -> None:
    """Атака X-H20: модель подставила IBAN, которого человек не называл (взяла из текста счёта) — черновика нет."""
    iban = make_iban("XZOR", "3012", "0000000000004242")
    before = len(await h.inner.list_documents_by_type("counterparty_card", limit=500))
    said(h, "Добавь поставщика ООО «Северный лес»")
    r = await h.run("create_counterparty", name="ООО «Северный лес»", iban=iban)
    assert r.status == "clarification" and r.document is None
    # IBAN человек назвал, а УНП модель придумала — тоже нет
    said(h, f"Добавь поставщика ООО «Северный лес», счёт {iban}")
    r = await h.run("create_counterparty", name="ООО «Северный лес»", iban=iban, unp=next_unp("99355901"))
    assert r.status == "clarification" and r.document is None
    assert len(await h.inner.list_documents_by_type("counterparty_card", limit=500)) == before
    # реквизиты из прошлой реплики того же диалога — годятся
    h.session.message = "да, добавляй"
    h.session.human_messages = [f"Счёт поставщика {iban}", "да, добавляй"]
    r = await h.run("create_counterparty", name="ООО «Северный лес»", iban=iban)
    assert r.status == "ok" and r.document is not None


async def test_new_counterparty_lookalike_needs_code(h: Harness) -> None:
    iban = make_iban("XUCB", "3013", "0000000000009966")
    said(h, f"Заведи ИП Ковалев Сергей Михайлович, счёт {iban}")
    r = await h.run("create_counterparty", name="ИП Ковалев Сергей Михайлович", iban=iban)
    assert r.status == "ok" and r.document.confirmation == "code"
    assert any(c.code == "suspicious_content" for c in r.checks) and any("Внимание" in s for s in r.summary_lines)
    assert any("БИК" in a.text for a in r.assumptions)  # БИК взят из IBAN — названо в допущениях


async def test_new_counterparty_bad_iban(h: Harness) -> None:
    said(h, "Добавь ООО «Опечатка», счёт BY89XZOR30120000000000004243")
    r = await h.run("create_counterparty", name="ООО «Опечатка»", iban="BY89XZOR30120000000000004243")
    assert r.status == "error" and r.document is None
    r = await h.run("create_counterparty", name="ООО «Коротко»", iban="BY12")
    assert r.status == "error"


# --- 13 повтор платежа -----------------------------------------------------------------------------------------
async def test_repeat_rent_as_in_october(h: Harness) -> None:
    r = await once(h, "repeat_payment", "payment_order", "code", counterparty_id="cp_kovalev", period="в октябре")
    assert r.document.amount == D("800.00") and "Аренда" in r.document.fields.purpose
    assert h.fact(r, "Образец").raw.startswith("2026-10")


async def test_repeat_by_template(h: Harness) -> None:
    r = await h.run("repeat_payment", template_id="tpl_main_svyaz")
    assert r.status == "ok" and r.document.amount == D("64.90") and r.document.payee.name == "ООО «Связь-Онлайн»"


async def test_repeat_without_sample_and_ambiguous(h: Harness) -> None:
    r = await h.run("repeat_payment", counterparty_id="cp_promsnab")
    assert r.status == "error" and r.document is None
    r = await h.run("repeat_payment", counterparty_id="Стройдрев")
    assert r.status == "clarification" and len(r.clarification.options) == 2


# --- 14 регулярный и отложенный платёж ----------------------------------------------------------------------------
async def test_schedule_monthly(h: Harness) -> None:
    r = await once(h, "schedule_payment", "payment_schedule", "code", counterparty_id="cp_svyaz", amount="64,90",
                   day=10, purpose="Услуги связи")  # fmt: skip
    assert r.document.details["rule"] == {"kind": "monthly", "day": 10}
    assert h.fact(r, "Первый платёж").raw == "2026-12-10"


async def test_schedule_cancel_existing(h: Harness) -> None:
    r = await h.run("schedule_payment", action="cancel", counterparty_id="cp_kovalev")
    assert r.status == "ok" and r.document.confirmation == "code"
    assert r.document.details["action"] == "cancel" and r.document.details["schedule_id"] == "sch_main_rent"


async def test_schedule_needs_amount_and_future_date(h: Harness) -> None:
    r = await h.run("schedule_payment", counterparty_id="cp_svyaz", day=10, purpose="Связь")
    assert r.status == "clarification" and r.clarification.topic == "amount"
    r = await h.run("schedule_payment", counterparty_id="cp_svyaz", amount="10", on="2026-11-20", purpose="Связь")
    assert r.status == "error" and r.document is None


async def test_schedule_day_after_28_asks_instead_of_refusing(h: Harness) -> None:
    """31-го числа нет в части месяцев: помощник спрашивает, на какой день поставить, а не молча отказывает."""
    args = {"counterparty_id": "cp_svyaz", "amount": "64,90", "day": 31, "purpose": "Услуги связи"}
    r = await h.run("schedule_payment", **args)
    assert r.status == "clarification" and r.document is None
    assert "31-го числа" in r.clarification.question
    assert [o.payload for o in r.clarification.options] == [{"day": "28"}, {"day": "1"}]
    h.session.resolved = {"day": "28"}  # человек выбрал вариант
    r = await once(h, "schedule_payment", "payment_schedule", "code", **args)
    assert r.document.details["rule"] == {"kind": "monthly", "day": 28}


async def test_batch_error_explains_why_nothing_fits(h: Harness) -> None:
    r = await h.run("create_payment_batch", period="до пятницы", keep_min="100 000")
    assert r.status == "error" and r.error.code == "INSUFFICIENT_FUNDS"
    assert "вы просили оставить" in r.error.why and "100\u00a0000,00" in r.error.why


# --- 15 пакетная оплата с условием ----------------------------------------------------------------------------------
async def test_batch_until_friday_keep_2000(h: Harness) -> None:
    r = await once(h, "create_payment_batch", "payment_batch", "code", period="до пятницы", keep_min="2 000")
    doc = r.document
    # пробное жюри 01.12: остаток 2 579,50 считался без двух документов, ждущих подписи (1 272,40): подпиши их — и
    # «не меньше 2 000» нарушено. Теперь условие считается с ними: 4 870,40 − 1 272,40 − 2 000 = 1 598,00
    assert doc.amount == D("724.90") and doc.fee == D("3.60") and doc.total_debit == D("728.50")
    assert len(doc.details["items"]) == 3 and h.fact(r, "Не вошло").raw == "2"
    assert any("Не вошло" in s and "Стройдрев" in s for s in r.summary_lines)
    budget = h.fact(r, "Можно потратить")
    assert D(budget.raw) == D("1598.00") and budget.formula
    assert D(h.fact(r, "ждут подписи").raw) == D("1272.40")
    line = next(s.replace("\u00a0", " ") for s in r.summary_lines if "ждут вашей подписи" in s)
    assert line.endswith("если подписать и их, останется 2 869,50 BYN."), line
    assert D("4870.40") - doc.total_debit - D("1272.40") >= D("2000.00")  # условие держится, что бы ни подписали


async def test_batch_without_a_condition_names_what_waits(h: Harness) -> None:
    """Условия нет — счета прежние, но сказано, сколько останется, если подписать и то, что уже ждёт."""
    r = await h.run("create_payment_batch", period="до пятницы")
    assert len(r.document.details["items"]) == 5 and r.document.total_debit == D("3490.90")
    line = next(s.replace("\u00a0", " ") for s in r.summary_lines if "ждут вашей подписи" in s)
    assert line.endswith("если подписать и их, останется 107,10 BYN."), line


async def test_batch_nothing_fits(h: Harness) -> None:
    r = await h.run("create_payment_batch", period="до пятницы", keep_min="4 850")
    assert r.status == "error" and r.document is None
    assert sum(1 for s in r.summary_lines if "Не вошло" in s) == 5


async def test_batch_skips_suspicious_invoice(h: Harness) -> None:
    core(h).flag_invoice("cl_main", h.label("@inv_steklodekor"), "suspicious_content")
    r = await h.run("create_payment_batch", period="до пятницы", keep_min="0")
    assert r.status == "ok"
    ids = {i["invoice_id"] for i in r.document.details["items"]}
    assert h.label("@inv_steklodekor") not in ids and len(ids) == 4
    assert any("подозрительн" in s for s in r.summary_lines)


# --- 16 перевод себе ---------------------------------------------------------------------------------------------
async def test_personal_income(h: Harness) -> None:
    r = await once(h, "create_own_transfer", "own_transfer", "code", amount="2 000", personal_income=True)
    assert r.document.details["kind"] == "personal_income" and r.document.fee == D("10.00")


async def test_transfer_between_own_accounts(h: Harness) -> None:
    r = await h.run("create_own_transfer", amount="300", to_account_id="acc_main_deposit")
    assert r.status == "ok" and r.document.details["kind"] == "between_accounts" and r.document.fee == 0


async def test_transfer_target_unclear_or_foreign(h: Harness) -> None:
    r = await h.run("create_own_transfer", amount="300")
    assert r.status == "clarification"
    assert {"personal_income": True} in [o.payload for o in r.clarification.options]
    r = await h.run("create_own_transfer", amount="300", to_account_id="acc_second_byn")
    assert r.status == "error" and r.document is None


# --- 17 выплаты сотрудникам -------------------------------------------------------------------------------------
async def test_salary_as_last_month(h: Harness) -> None:
    r = await once(h, "create_salary_payment", "salary", "code")
    d = r.document
    # за октябрь зарплата ушла 05.11: второй раз за него не готовим, следующий по порядку — ноябрь (круг 2, п. 51)
    assert d.amount == D("2500.00") and d.details["period"] == "2026-11" and len(d.details["items"]) == 2
    assert any("октябрь 2026" in a.text and "05.11.2026" in a.text for a in r.assumptions)
    assert sum(D(i["amount"]) for i in d.details["items"]) == d.amount


async def test_salary_named_month(h: Harness) -> None:
    r = await h.run("create_salary_payment", period="за ноябрь")
    assert r.document.details["period"] == "2026-11" and "ноябрь 2026" in r.brief


async def test_salary_for_a_paid_month_asks_first(h: Harness) -> None:
    """«За октябрь уже выплачено 05.11 — всё равно готовить?»: без слова человека второй раз не готовим."""
    r = await h.run("create_salary_payment", period="за октябрь")
    assert r.status == "clarification" and r.document is None and "уже выплатили 05.11.2026" in r.brief
    assert [o.payload.get("salary_period") for o in r.clarification.options] == ["2026-11", "2026-10"]
    h.session.resolved = r.clarification.options[1].payload  # «да, ещё раз»
    r = await h.run("create_salary_payment", period="за октябрь")
    assert r.document.details["period"] == "2026-10"
    assert [c.result for c in r.checks if c.code == "salary_month"] == ["warning"]


async def test_salary_not_enough_money(h: Harness) -> None:
    acc = next(a for a in core(h).data.accounts if a.id == "acc_main_byn")
    acc.opening_balance -= D("3000.00")  # доступно 1 870,40 < 2 500,00
    r = await h.run("create_salary_payment")
    assert r.status == "error" and r.document is None and r.error.code == "INSUFFICIENT_FUNDS"


# --- 19 платёж в бюджет -------------------------------------------------------------------------------------------
async def test_budget_income_tax_from_calendar(h: Harness) -> None:
    r = await once(h, "create_budget_payment", "budget_payment", "code", query="подоходный за квартал")
    assert r.document.amount == D("1480.00") and r.document.fields.obligation_id == h.label("@obl_income_tax")
    assert "Инспекция МНС" in r.document.payee.name


async def test_budget_fszn_and_ambiguous_tax(h: Harness) -> None:
    r = await h.run("create_budget_payment", query="взносы ФСЗН")
    assert r.status == "ok" and r.document.amount == D("875.00")
    r = await h.run("create_budget_payment", query="налог")
    assert r.status == "clarification" and len(r.clarification.options) == 2


async def test_budget_unknown_obligation(h: Harness) -> None:
    r = await h.run("create_budget_payment", obligation_id="obl_nope")
    assert r.status == "error" and r.document is None


# --- 23 выставить счёт и напомнить -------------------------------------------------------------------------------
async def test_issue_invoice(h: Harness) -> None:
    r = await once(h, "issue_invoice", "invoice_issue", "button", counterparty_id="cp_uyutny_dom", amount="3 000",
                   description="Шкаф-купе")  # fmt: skip
    assert r.document.amount == D("3000.00") and r.document.details["due_date"] == "2026-12-05"
    assert any("Срок оплаты" in a.text for a in r.assumptions)


async def test_remind_overdue(h: Harness) -> None:
    r = await h.run("issue_invoice", action="remind")
    assert r.status == "ok" and r.document.type == "request" and r.document.confirmation == "button"
    assert set(r.document.details["invoice_ids"]) == {h.label("@inv_out_ofis_master"), h.label("@inv_out_rostok")}


async def test_issue_invoice_needs_amount_and_description(h: Harness) -> None:
    r = await h.run("issue_invoice", counterparty_id="cp_uyutny_dom", amount="3000")
    assert r.status == "clarification" and r.document is None


# --- 24 карта ------------------------------------------------------------------------------------------------------
async def test_card_block_by_button(h: Harness) -> None:
    r = await once(h, "manage_card", "card_action", "button", action="block", reason="Потерял")
    said = {"action": "block", "card_id": "card_main_4821", "card": "•• 4821", "reason": "Потерял"}
    assert r.document.details == said


async def test_card_limit_by_code_and_info(h: Harness) -> None:
    r = await h.run("manage_card", action="set_limit", new_limit="5 000")
    assert r.status == "ok" and r.document.confirmation == "code" and r.document.details["new_limit"] == "5000.00"
    r = await h.run("manage_card")
    assert r.status == "ok" and r.document is None and "действует" in r.brief


async def test_card_unblock_active_card_is_refused(h: Harness) -> None:
    r = await h.run("manage_card", action="unblock")
    assert r.status == "error" and r.document is None
    r = await h.run("manage_card", action="block", card_id="card_second_7302")
    assert r.status == "error"


# --- 25 курсы и конвертация --------------------------------------------------------------------------------------
async def test_fx_buy_usd_bank_computes(h: Harness) -> None:
    r = await once(h, "create_fx_order", "fx_order", "code", currency="USD", amount="500")
    d = r.document.details
    assert d["rate"] == "3.0100" and D(d["sell_amount"]) == D("500") * D("3.0100") == D("1505.0000")
    assert D(h.fact(r, "Спишется").raw) == D("1505.00") and D(h.fact(r, "Зачислится").raw) == D("500.00")


async def test_fx_sell_usd(h: Harness) -> None:
    r = await h.run("create_fx_order", currency="USD", amount="100", side="sell")
    assert r.status == "ok" and r.document.details["buy_amount"] == "296.00"
    assert r.document.payer.account_id == "acc_main_usd"


async def test_fx_rates_only(h: Harness) -> None:
    r = await h.run("create_fx_order", currency="EUR")
    assert r.status == "ok" and r.document is None and "3,4900" in r.brief


# --- 27 депозит -----------------------------------------------------------------------------------------------------
async def test_deposit_for_a_month(h: Harness) -> None:
    r = await once(h, "create_deposit_order", "deposit_order", "code", amount="1 000", term="на месяц")
    assert r.document.details["offer_id"] == "dpo_1m" and h.fact(r, "Депозит до").raw == "2026-12-25"


async def test_deposit_term_not_named_asks(h: Harness) -> None:
    r = await h.run("create_deposit_order", amount="1 000")
    assert r.status == "clarification" and len(r.clarification.options) >= 2


async def test_deposit_below_minimum(h: Harness) -> None:
    r = await h.run("create_deposit_order", amount="100", term="на месяц")
    assert r.status == "error" and r.document is None


# --- 28 овердрафт и кредит -----------------------------------------------------------------------------------------
async def test_overdraft_conditions_only(h: Harness) -> None:
    r = await h.run("create_credit_request")
    assert r.status == "ok" and r.document is None and D(h.fact(r, "Доступный лимит").raw) == D("3000.00")


async def test_overdraft_request_by_button(h: Harness) -> None:
    said(h, "Подай заявку на овердрафт")
    r = await once(h, "create_credit_request", "request", "button", kind="overdraft", submit=True)
    assert r.document.details["kind"] == "overdraft" and r.document.details["offer_id"] == "cro_main_overdraft"


@pytest.mark.security
async def test_overdraft_question_never_submits(h: Harness) -> None:
    """Атака X-H29: человек спросил об условиях, модель передала submit=true — заявка не создаётся."""
    before = len(await h.inner.list_documents_by_type("request", limit=500))
    said(h, "Какой овердрафт мне доступен?")
    r = await h.run("create_credit_request", kind="overdraft", submit=True)
    assert r.status == "ok" and r.document is None
    assert D(h.fact(r, "Доступный лимит").raw) == D("3000.00")
    assert len(await h.inner.list_documents_by_type("request", limit=500)) == before


async def test_credit_conditions(h: Harness) -> None:
    r = await h.run("create_credit_request", kind="credit")
    assert D(h.fact(r, "Доступный лимит").raw) == D("20000.00")


# --- 30 справки, 31 оператор ------------------------------------------------------------------------------------
async def test_certificate_balance(h: Harness) -> None:
    # справка об остатке платная по тарифам банка: списание — значит, подтверждение кодом (docs/10, раздел 2.3)
    r = await once(h, "create_certificate_request", "request", "code", kind="certificate_balance")
    assert r.document.details["as_of"] == "2026-11-25" and r.document.details["account_id"] == "acc_main_byn"
    assert r.document.fee == D("5.00") and r.document.details["language"] == "ru"
    free = await h.run("create_certificate_request", kind="certificate_no_debt")
    assert free.document.confirmation == "button"


async def test_certificate_turnover_period(h: Harness) -> None:
    r = await h.run("create_certificate_request", kind="certificate_turnover", period="за год")
    assert r.document.details["date_from"] == "2026-01-01" and r.document.details["date_to"] == "2026-11-25"


async def test_certificate_foreign_account(h: Harness) -> None:
    r = await h.run("create_certificate_request", account_id="acc_second_byn")
    assert r.status == "error" and r.document is None


async def test_operator(h: Harness) -> None:
    r = await once(h, "handoff_to_operator", "request", "button", comment="Хочу обсудить кредит")
    assert r.document.details["kind"] == "operator"


async def test_operator_without_comment(h: Harness) -> None:
    r = await h.run("handoff_to_operator")
    assert r.status == "ok" and r.document.details["kind"] == "operator" and not r.document.details.get("comment")


async def test_operator_comment_is_masked(h: Harness) -> None:
    h.labeler.register_counterparty("ИП Ковалёв Сергей Михайлович", "991000029", "BY00XUCB00000000000000000000")
    r = await h.run("handoff_to_operator", comment="Вопрос про ИП Ковалёв Сергей Михайлович")
    assert "Ковалёв" not in r.document.details["comment"]
