"""Готовые учебные клиенты банка А, кроме мебели: кофейня и грузоперевозки (docs/21, раздел 1.1, пункт 2; 17.3).

У каждого своё дело, получатели, операции за восемь месяцев, счета на оплату, карта, налоги и сотрудники. Данные строятся
после данных показа и своими генераторами случайных чисел: у клиентов показа не меняется ни строка. Деньги сходятся:
остаток на начало истории подобран под остаток в день T, остаток после каждой строки пересчитан.

Все люди, компании, УНП и счета вымышлены.
"""

# ruff: noqa: E501  — длинные строки: таблицы исходных данных

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from apps.common import moneylogic as ml
from apps.common.money import format_money, q
from apps.mockbank.seed import (
    PACKAGE_FEE,
    ROMAN,
    Account,
    AcquiringSettlement,
    Card,
    Client,
    Counterparty,
    CreditOffer,
    Employee,
    Invoice,
    InvoiceItem,
    Limit,
    Loan,
    Obligation,
    PaymentSchedule,
    PaymentTemplate,
    Terminal,
    _fit_opening,
    add_months,
    month_name,
    nearest_friday,
    next_business_day,
    next_monthly,
    on_day,
    prev_business_day,
    quarter_of,
    vat_of,
)

if TYPE_CHECKING:
    from apps.mockbank.seed import _Gen

D = Decimal
HISTORY_MONTHS = 7  # столько полных месяцев до текущего
YAS, ZOR, PUS, KAZ = "XYASBY2X", "XZORBY2X", "XPUSBY2X", "XKAZBY2X"
COFFEE_BYN = D("2684.15")
CARGO_BYN = D("7905.60")
CARGO_EUR = D("640.00")


@dataclass
class _Book:
    """Клиент и его события: каждое ложится в свой день истории, порядок в дне — как задан."""

    g: _Gen
    client: Client
    account: Account
    start: date
    rng: random.Random

    def __post_init__(self) -> None:
        self.events: list[tuple[date, int, Callable[[date], object]]] = []

    @property
    def t(self) -> date:
        return self.g.t

    def plan(self, d: date, action: Callable[[date], object], order: int = 5) -> None:
        if self.start <= d < self.t:
            self.events.append((d, order, action))

    def run(self) -> None:
        for day, _, action in sorted(self.events, key=lambda e: (e[0], e[1])):
            action(day)
        self.events.clear()

    # --- что бывает у любого предпринимателя ---------------------------------------------------------------------
    def pay(self, d: date, cp: Counterparty, amount: Decimal, purpose: str, *, category: str = "supplier",
            invoice: Invoice | None = None, status: str = "EXECUTED"):  # fmt: skip
        return self.g.document(self.client, self.account, d, doc_type="payment_order", amount=amount, cp=cp,
                               category=category, invoice=invoice, purpose=purpose, status=status)  # fmt: skip

    def invoice_paid(self, cp: Counterparty, d: date, number: str, amount: str | Decimal, what: str, unit: str,
                     *, category: str = "supplier", vat: bool = True, code: str = "") -> None:  # fmt: skip
        """Счёт поставщика и платёж по нему."""
        if not (self.start <= d < self.t):
            return
        amt = q(D(amount))
        inv = self.g.invoice(self.client, "incoming", cp, number, d - timedelta(days=5), d + timedelta(days=5), amt, what,
                             [InvoiceItem(what, D("1"), unit, amt)], vat=vat)  # fmt: skip
        tail = f"В т. ч. НДС 20 % — {format_money(vat_of(amt))}" if vat else "Без НДС"
        self.plan(d, lambda day: self.pay(
            day, cp, amt, f"Оплата по счёту № {number} от {inv.issued_at:%d.%m.%Y} за {what.lower()}. {tail}",
            category=category, invoice=inv))  # fmt: skip

    def unpaid(self, cp: Counterparty, label: str, number: str, issued: date, due: date, amount: str, what: str,
               unit: str = "компл.", vat: bool = True) -> Invoice:  # fmt: skip
        amt = D(amount)
        inv = self.g.invoice(self.client, "incoming", cp, number, issued, due, amt, what,
                             [InvoiceItem(what, D("1"), unit, amt)], vat=vat)  # fmt: skip
        self.g.label(label, inv.id)
        return inv

    def customer(self, cp: Counterparty, days_ago: list[int], sums: list[str], what: str, prefix: str) -> None:
        for ago, amount in zip(days_ago, sums, strict=True):
            paid = prev_business_day(self.t - timedelta(days=ago))
            if paid < self.start:
                continue
            number = f"{prefix}-{paid:%y%m}-{len(self.g.data.invoices) + 1}"
            inv = self.g.invoice(self.client, "outgoing", cp, number, paid - timedelta(days=9),
                                 paid + timedelta(days=5), D(amount), what)  # fmt: skip

            def _paid(d: date, inv=inv) -> None:
                self.g.tx(self.client, self.account, self.g.at(d), "credit", inv.amount,
                          f"Оплата по счёту № {inv.number}. {what}. Без НДС", "customer", cp=cp)  # fmt: skip
                inv.status, inv.paid_amount = "paid", inv.amount

            self.plan(paid, _paid)

    def owes(self, cp: Counterparty, label: str, issued: date, due: date, amount: str, what: str, prefix: str) -> None:
        number = f"{prefix}-{issued:%y%m}-{len(self.g.data.invoices) + 1}"
        inv = self.g.invoice(self.client, "outgoing", cp, number, issued, due, D(amount), what)
        self.g.label(label, inv.id)

    def months(self) -> list[date]:
        out, month = [], self.start
        while month <= self.t:
            out.append(month)
            month = add_months(month, 1)
        return out

    def monthly_money(self, imns: Counterparty, fszn: Counterparty, own_card: Counterparty, employees: list[Employee],
                      personal: list[int], agent: str, social: str, quarter: list[str], next_quarter: str) -> None:  # fmt: skip
        """Зарплата, налоги, взносы, плата за пакет и перевод себе — каждый месяц."""
        g, client, acc, t = self.g, self.client, self.account, self.t
        payroll = sum((e.salary for e in employees), D("0"))
        key = client.profile
        for n, month in enumerate(self.months(), start=1):
            y, m = month.year, month.month
            prev = add_months(month, -1)
            pay_day = next_business_day(on_day(y, m, 6))
            if payroll:
                self.plan(pay_day, lambda d, pm=prev, k=n: g.document(
                    client, acc, d, doc_type="salary", amount=payroll, category="salary",
                    payee=(f"Работники по ведомости № {k}", client.unp, acc.iban, "XUCBBY2X"),
                    purpose=f"Заработная плата за {month_name(pm)} по ведомости № {k}"), 2)  # fmt: skip
            self._obligation(imns, f"obl_{key}_agent_{y}{m:02d}", "tax", "income_tax_agent",
                             f"Подоходный налог с зарплаты работников за {month_name(prev)}", "ИМНС", month_name(prev),
                             pay_day, pay_day, agent, "00102",
                             f"Подоходный налог с заработной платы работников за {month_name(prev)}", "tax")  # fmt: skip
            self._obligation(fszn, f"obl_{key}_fszn_{y}{m:02d}", "fszn", "fszn_employees",
                             f"Взносы в ФСЗН за работников за {month_name(prev)}", "ФСЗН", month_name(prev),
                             on_day(y, m, 25), prev_business_day(on_day(y, m, 23)), social, "00201",
                             f"Обязательные страховые взносы за работников за {month_name(prev)}", "fszn")  # fmt: skip
            self.plan(on_day(y, m, 3), lambda d: g.tx(
                client, acc, g.at(d, 8, 20), "debit", PACKAGE_FEE, f"Плата за пакет услуг «Старт» за {month_name(d)}",
                "bank_fee", cp_name=g.bank_name), 0)  # fmt: skip
            amount = D(str(self.rng.choice(personal)))
            self.plan(next_business_day(on_day(y, m, 18)), lambda d, a=amount: g.document(
                client, acc, d, doc_type="own_transfer", amount=a, cp=own_card, category="personal_income",
                purpose="Перевод собственных средств индивидуального предпринимателя на личную карту"))  # fmt: skip
        n, upcoming = 0, False
        for year in (t.year - 1, t.year, t.year + 1):
            for due_month in (1, 4, 7, 10):
                due = date(year, due_month, 22)
                end = add_months(due, -1)
                period = f"{ROMAN[quarter_of(end)]} квартал {end.year}"
                if self.start <= due < t:
                    amount_, n = quarter[n % len(quarter)], n + 1
                elif due >= t and not upcoming:
                    amount_, upcoming = next_quarter, True
                else:
                    continue
                self._obligation(imns, f"obl_{key}_income_{end.year}q{quarter_of(end)}", "tax", "income_tax",
                                 f"Подоходный налог ИП за {period}", "ИМНС", period, due,
                                 prev_business_day(due - timedelta(days=2)), amount_, "00101",
                                 f"Подоходный налог с доходов индивидуального предпринимателя, {period}", "tax")  # fmt: skip
        # ближайшие платежи того же вида — следующего месяца, если в этом уже заплачено
        nxt = add_months(date(t.year, t.month, 1), 1)
        day = next_business_day(on_day(nxt.year, nxt.month, 6))
        if next_business_day(on_day(t.year, t.month, 6)) < t:
            self._obligation(imns, f"obl_{key}_agent_{nxt:%Y%m}", "tax", "income_tax_agent",
                             f"Подоходный налог с зарплаты работников за {month_name(add_months(nxt, -1))}", "ИМНС",
                             month_name(add_months(nxt, -1)), day, day, agent, "00102", "", "tax")  # fmt: skip
        if prev_business_day(on_day(t.year, t.month, 23)) < t:
            self._obligation(fszn, f"obl_{key}_fszn_{nxt:%Y%m}", "fszn", "fszn_employees",
                             f"Взносы в ФСЗН за работников за {month_name(add_months(nxt, -1))}", "ФСЗН",
                             month_name(add_months(nxt, -1)), on_day(nxt.year, nxt.month, 25),
                             on_day(nxt.year, nxt.month, 23), social, "00201", "", "fszn")  # fmt: skip

    def _obligation(self, cp: Counterparty, obl_id: str, kind: str, subkind: str, title: str, authority: str,
                    period: str, due: date, pay_on: date, amount: str, code: str, purpose: str,
                    category: str) -> None:  # fmt: skip
        if D(amount) <= 0 or any(o.id == obl_id for o in self.g.data.obligations):
            return
        obl = Obligation(obl_id, self.client.id, kind, subkind, title, authority, period, due, D(amount), "BYN", cp.id,
                         code)  # fmt: skip
        self.g.data.obligations.append(obl)
        if pay_on < self.start:
            self.g.data.obligations.remove(obl)  # до начала истории: ни платежа, ни строки календаря
            return
        self.plan(pay_on, lambda d: self.g.document(
            self.client, self.account, d, doc_type="budget_payment", amount=obl.amount, cp=cp, category=category,
            obligation=obl, purpose=purpose), 3)  # fmt: skip

    def acquiring(self, terminal: Terminal, low: int, high: int, percent: str = "1.8", weekend: str = "1.7") -> None:
        """Зачисление по терминалу каждый рабочий день, в понедельник — за выходные."""
        d = self.start
        while d < self.t:
            if d.weekday() < 5:
                days = 3 if d.weekday() == 0 else 1
                ops = self.rng.randint(18, 46) * days
                gross = q(D(self.rng.randint(low, high)) / 100 * (D(weekend) if days == 3 else 1))
                fee = q(gross * D(percent) / 100)

                def _acq(day: date, gross=gross, fee=fee, ops=ops) -> None:
                    sales = day - timedelta(days=1)
                    tr = self.g.tx(self.client, self.account, self.g.at(day, 7, 40), "credit", gross - fee,
                                   f"Зачисление по эквайрингу за {sales:%d.%m.%Y}, терминал {terminal.id[-3:]}, "
                                   f"операций: {ops}, сумма {format_money(gross)}, комиссия {format_money(fee)}",
                                   "acquiring", cp_name=f"Эквайринг, терминал {terminal.id[-3:]}")  # fmt: skip
                    self.g.data.settlements.append(AcquiringSettlement(
                        f"acq_{tr.id}", self.client.id, terminal.id, sales, ops, gross, fee, gross - fee, tr.id))

                self.plan(d, _acq, 0)
            d += timedelta(days=1)

    def card_row(self, d: date, card: Card, city: str, merchant: str, mcc: str, low: int, high: int) -> None:
        amount = q(D(self.rng.randint(low, high)) / 100)
        if amount == PACKAGE_FEE:
            amount += D("0.10")
        hour, minute = self.rng.randint(8, 20), self.rng.randint(0, 59)

        def _tx(day: date) -> None:
            tr = self.g.tx(self.client, self.account, self.g.at(day, hour, minute), "debit", amount,
                           f"Оплата картой {card.masked_pan}: {merchant}, {city}", "other", cp_name=merchant)  # fmt: skip
            tr.mcc = mcc

        self.plan(d, _tx, 6)

    def finish(self, target: Decimal, employees: list[Employee]) -> None:
        t = self.t
        for obl in self.g.data.obligations:
            if obl.client_id == self.client.id and obl.status == "upcoming" and obl.due_date < t:
                obl.status = "overdue"
        paid = [d.executed_at.date() for d in self.g.data.documents
                if d.client_id == self.client.id and d.type == "salary" and d.executed_at]  # fmt: skip
        for emp in employees:
            emp.last_paid_at = max(paid, default=None)
        _fit_opening(self.g.data, self.account, target)


def add_clients(g: _Gen) -> None:
    """Добавить готовых клиентов к уже построенным данным показа."""
    g.unp_next["ready"] = 99_510_001
    start = add_months(date(g.t.year, g.t.month, 1), -HISTORY_MONTHS)
    _coffee(g, start)
    _cargo(g, start)


def _limits(g: _Gen, client: Client, single: str, daily: str, monthly: str) -> None:
    for code, amount in (("SINGLE_PAYMENT", single), ("DAILY_OUTGOING", daily), ("MONTHLY_OUTGOING", monthly)):
        g.data.limits.append(Limit(client.id, code, D(amount)))


def _coffee(g: _Gen, start: date) -> None:
    t = g.t
    rng = random.Random(g.data.seed + 3100)
    g.rng = rng
    friday = nearest_friday(t)
    client = g.client(
        "coffee",
        full_name="Индивидуальный предприниматель Дорохович Инга Валерьевна",
        display_name="ИП Дорохович И. В.",
        unp=g.unp("ready"),
        address="г. Брест, ул. Выдуманная, 3, пом. 1",
        phone="+375 29 555-07-31",
        tariff_plan="Старт",
        registered_at=date(2023, 10, 9),
        activity="Кофейня",
    )
    acc = g.account(client, "byn", "current", "BYN", "Расчётный счёт BYN", date(2023, 10, 16), "3013", is_default=True)
    g.label("@coffee_acc_byn", acc.id)
    card = Card("card_coffee_3390", client.id, acc.id, "**** 3390", "INGA DOROKHOVICH", "02/29", "active", D("2000.00"),
                D("600.00"), "Бизнес-карта")  # fmt: skip
    g.data.cards.append(card)
    term = Terminal("term_coffee_101", client.id, "Терминал 101, стойка", "г. Брест, ул. Выдуманная, 3")
    g.data.terminals.append(term)
    _limits(g, client, "10000.00", "15000.00", "60000.00")
    since = date(2024, 1, 8)
    beans = g.cp(client, "zernoplamya", "legal", "ООО «Зерно и пламя»", "Зерно и пламя", YAS, ["поставщик", "кофе"], since)
    milk = g.cp(client, "versta", "legal", "ООО «Молочная верста»", "Молочная верста", ZOR, ["поставщик", "молоко"], since)
    bakery = g.cp(client, "sdobny", "legal", "ООО «Сдобный дом»", "Сдобный дом", PUS, ["поставщик", "выпечка"], since)
    rent = g.cp(client, "leschuk", "individual_entrepreneur", "ИП Лещук Николай Антонович", "Лещук Н. А.", "XUCBBY2X",
                ["аренда"], since)  # fmt: skip
    net = g.cp(client, "iskra", "legal", "ООО «Искра-Связь»", "Искра-Связь", ZOR, ["связь"], since)
    books = g.cp(client, "gramota", "legal", "ООО «Бух-Грамота»", "Бух-Грамота", YAS, ["бухгалтерия"], since)
    cups = g.cp(client, "stakan", "legal", "ЧУП «Бумажный стакан»", "Бумажный стакан", PUS, ["поставщик", "упаковка"],
                since)  # fmt: skip
    office = g.cp(client, "zavtrak", "legal", "ООО «Деловой завтрак»", "Деловой завтрак", YAS, ["покупатель"], since)
    library = g.cp(client, "bibliodom", "legal", "ЧУП «Библио-Дом»", "Библио-Дом", ZOR, ["покупатель"], since)
    imns = g.cp(client, "imns", "budget", "Инспекция МНС по Московскому району г. Бреста", "ИМНС", KAZ,
                ["бюджет", "налоги"], since)  # fmt: skip
    fszn = g.cp(client, "fszn", "budget", "Отдел ФСЗН Московского района г. Бреста", "ФСЗН", KAZ, ["бюджет", "ФСЗН"],
                since)  # fmt: skip
    own_card = g.cp(client, "own_card", "person", "Дорохович Инга Валерьевна (личная карта)", "Личная карта",
                    "XUCBBY2X", ["своя карта", "личный доход"], since, unp=client.unp)  # fmt: skip
    g.label("@coffee_cp_beans", beans.id)
    employees = [
        Employee("emp_coffee_1", client.id, "Гаврилюк Полина Сергеевна", "Бариста", D("890.00"), g.iban(YAS, "3404"), YAS),
        Employee("emp_coffee_2", client.id, "Мацкевич Егор Денисович", "Бариста", D("860.00"),
                 g.iban("XUCBBY2X", "3404"), "XUCBBY2X"),
    ]  # fmt: skip
    g.data.employees.extend(employees)
    g.data.templates.append(PaymentTemplate(
        "tpl_coffee_rent", client.id, "Аренда кофейни — Лещук", acc.id, rent.id, D("950.00"), "BYN",
        "Аренда помещения кофейни по договору № 3-П от 08.01.2024. Без НДС"))  # fmt: skip
    g.data.schedules.append(PaymentSchedule(
        "sch_coffee_rent", client.id, "Аренда 2-го числа — Лещук", acc.id, rent.id, D("950.00"), "BYN",
        "Аренда помещения кофейни по договору № 3-П от 08.01.2024. Без НДС", {"kind": "monthly", "day": 2},
        next_monthly(t + timedelta(days=1), 2), "active", created_at=t - timedelta(days=150)))  # fmt: skip

    book = _Book(g, client, acc, start, rng)
    for month in book.months():
        y, m = month.year, month.month
        prev = add_months(month, -1)
        book.plan(next_business_day(on_day(y, m, 2)), lambda d, mo=month: book.pay(
            d, rent, D("950.00"),
            f"Аренда помещения кофейни по договору № 3-П от 08.01.2024 за {month_name(mo)}. Без НДС",
            category="rent"), 1)  # fmt: skip
        book.invoice_paid(net, next_business_day(on_day(y, m, 9)), f"ИС-{prev:%y%m}", "41.50",
                          f"Связь и интернет за {month_name(prev)}", "мес.", category="other", vat=False)  # fmt: skip
        book.invoice_paid(books, next_business_day(on_day(y, m, 12)), f"БГ-{prev:%y%m}", "160.00",
                          f"Бухгалтерское обслуживание за {month_name(prev)}", "мес.", category="other",
                          vat=False)  # fmt: skip
        for k, day in enumerate((5, 15, 25), start=1):
            book.invoice_paid(milk, next_business_day(on_day(y, m, day)), f"МВ-{month:%y%m}/{k}",
                              q(D(rng.randint(19800, 28600)) / 100), "Молоко и сливки", "поставка")  # fmt: skip
        for k, day in enumerate((8, 22), start=1):
            book.invoice_paid(beans, next_business_day(on_day(y, m, day)), f"{month:%m}{k}7",
                              q(D(rng.randint(52000, 78000)) / 100), "Кофе в зёрнах", "кг")  # fmt: skip
        for k, day in enumerate((4, 11, 18, 26), start=1):
            book.invoice_paid(bakery, next_business_day(on_day(y, m, day)), f"СД-{month:%m}{k}",
                              q(D(rng.randint(16400, 23800)) / 100), "Выпечка и десерты", "поставка")  # fmt: skip
        book.invoice_paid(cups, next_business_day(on_day(y, m, 14)), f"С-{month:%y%m}",
                          q(D(rng.randint(14200, 21400)) / 100), "Стаканы, крышки и салфетки", "компл.")  # fmt: skip
        for _ in range(rng.randint(2, 3)):
            book.card_row(on_day(y, m, rng.randint(1, 28)), card, "Брест", "Универсам «Мухавец»", "5411", 1600, 5400)
        for _ in range(rng.randint(1, 2)):
            book.card_row(on_day(y, m, rng.randint(1, 28)), card, "Брест", "Хозтовары «Полка»", "5251", 1100, 4200)
        book.card_row(on_day(y, m, 7), card, "Брест", "Объявления «Дошка»", "7311", 3500, 3500)
        book.card_row(on_day(y, m, rng.randint(9, 27)), card, "Брест", "Такси «Экипаж»", "4121", 800, 1900)
    book.customer(office, [205, 174, 143, 112, 81, 50, 19],
                  ["420.00", "455.00", "390.00", "510.00", "475.00", "530.00", "495.00"], "Кофе-брейки для офиса", "К")
    book.customer(library, [188, 118, 46], ["260.00", "310.00", "285.00"], "Кофе для мероприятий", "К")
    book.acquiring(term, 24100, 39700)
    book.monthly_money(imns, fszn, own_card, employees, [1100, 1200, 1300, 1400], "227.50", "612.50",
                       ["640.00", "705.00", "690.00"], "725.00")  # fmt: skip
    book.run()

    draft = book.pay(t - timedelta(days=1), cups, D("174.80"),
                     "Оплата за стаканы и крышки по накладной № 52. "
                     f"В т. ч. НДС 20 % — {format_money(vat_of(D('174.80')))}", status="DRAFT")  # fmt: skip
    g.label("@coffee_doc_draft", draft.id)
    book.unpaid(beans, "@coffee_inv_beans", "1129", t - timedelta(days=4), friday, "648.00", "Кофе в зёрнах", "кг")
    book.unpaid(milk, "@coffee_inv_milk", f"МВ-{t:%y%m}/4", t - timedelta(days=2), friday + timedelta(days=3), "231.40",
                "Молоко и сливки", "поставка")  # fmt: skip
    book.unpaid(bakery, "@coffee_inv_bakery", "СД-204", t - timedelta(days=3), friday, "198.60", "Выпечка и десерты",
                "поставка")  # fmt: skip
    book.unpaid(net, "@coffee_inv_net", f"ИС-{t:%y%m}", t - timedelta(days=2), friday + timedelta(days=5), "41.50",
                f"Связь и интернет за {month_name(t)}", "мес.", vat=False)  # fmt: skip
    book.owes(office, "@coffee_out_office", t - timedelta(days=15), t - timedelta(days=4), "512.00",
              "Кофе-брейки для офиса", "К")  # fmt: skip
    book.owes(library, "@coffee_out_library", t - timedelta(days=3), t + timedelta(days=11), "295.00",
              "Кофе для мероприятий", "К")  # fmt: skip
    book.finish(COFFEE_BYN, employees)


def _cargo(g: _Gen, start: date) -> None:
    t = g.t
    rng = random.Random(g.data.seed + 4200)
    g.rng = rng
    friday = nearest_friday(t)
    client = g.client(
        "cargo",
        full_name="Индивидуальный предприниматель Ярошевич Вадим Петрович",
        display_name="ИП Ярошевич В. П.",
        unp=g.unp("ready"),
        address="г. Могилёв, ул. Небывалая, 28",
        phone="+375 33 555-09-84",
        tariff_plan="Старт",
        registered_at=date(2021, 5, 24),
        activity="Грузоперевозки",
    )
    acc = g.account(client, "byn", "current", "BYN", "Расчётный счёт BYN", date(2021, 6, 1), "3013", is_default=True)
    eur = g.account(client, "eur", "currency", "EUR", "Валютный счёт EUR", start + timedelta(days=12), "3013")
    g.label("@cargo_acc_byn", acc.id)
    g.label("@cargo_acc_eur", eur.id)
    card = Card("card_cargo_7718", client.id, acc.id, "**** 7718", "VADIM YAROSHEVICH", "08/28", "active", D("4000.00"),
                D("1200.00"), "Бизнес-карта")  # fmt: skip
    g.data.cards.append(card)
    _limits(g, client, "20000.00", "30000.00", "120000.00")
    g.data.credit_offers.append(CreditOffer("cro_cargo_overdraft", client.id, "overdraft", D("5000.00"), D("14.5"), 12,
                                            "Погашение поступлениями на счёт, без залога",
                                            "Овердрафт к расчётному счёту BYN"))  # fmt: skip
    since = date(2023, 3, 6)
    fuel = g.cp(client, "dizeldvor", "legal", "ООО «Дизель-Двор»", "Дизель-Двор", ZOR, ["поставщик", "топливо"], since)
    tires = g.cp(client, "prichal", "legal", "ООО «Шинный причал»", "Шинный причал", PUS, ["поставщик", "шины"], since)
    repair = g.cp(client, "bondar", "individual_entrepreneur", "ИП Бондарь Роман Ильич", "Бондарь Р. И.", YAS,
                  ["ремонт", "обслуживание"], since)  # fmt: skip
    yard = g.cp(client, "avtodvor", "legal", "ООО «Автодвор-7»", "Автодвор-7", "XUCBBY2X", ["аренда", "стоянка"], since)
    leasing = g.cp(client, "koleso", "legal", "ООО «Лизинг-Колесо»", "Лизинг-Колесо", YAS, ["лизинг"], since)
    net = g.cp(client, "racia", "legal", "ООО «Рация»", "Рация", ZOR, ["связь"], since)
    books = g.cp(client, "putevoy", "legal", "ООО «Путевой лист»", "Путевой лист", PUS, ["бухгалтерия"], since)
    sklad = g.cp(client, "torgsklad", "legal", "ООО «ТоргСклад-Юг»", "ТоргСклад-Юг", YAS, ["покупатель"], since)
    mebel = g.cp(client, "dveri", "legal", "ЧУП «Двери и точка»", "Двери и точка", ZOR, ["покупатель"], since)
    north = g.cp(client, "yaschik", "legal", "ООО «Северный ящик»", "Северный ящик", "XUCBBY2X", ["покупатель"], since)
    imns = g.cp(client, "imns", "budget", "Инспекция МНС по Октябрьскому району г. Могилёва", "ИМНС", KAZ,
                ["бюджет", "налоги"], since)  # fmt: skip
    fszn = g.cp(client, "fszn", "budget", "Отдел ФСЗН Октябрьского района г. Могилёва", "ФСЗН", KAZ,
                ["бюджет", "ФСЗН"], since)  # fmt: skip
    own_card = g.cp(client, "own_card", "person", "Ярошевич Вадим Петрович (личная карта)", "Личная карта", "XUCBBY2X",
                    ["своя карта", "личный доход"], since, unp=client.unp)  # fmt: skip
    g.label("@cargo_cp_fuel", fuel.id)
    employees = [
        Employee("emp_cargo_1", client.id, "Шпак Геннадий Олегович", "Водитель", D("1720.00"),
                 g.iban("XUCBBY2X", "3404"), "XUCBBY2X"),
    ]  # fmt: skip
    g.data.employees.extend(employees)
    g.data.templates.append(PaymentTemplate(
        "tpl_cargo_leasing", client.id, "Лизинг тягача — Лизинг-Колесо", acc.id, leasing.id, D("1180.00"), "BYN",
        "Лизинговый платёж по договору № ЛК-204 от 06.03.2023. В т. ч. НДС 20 %"))  # fmt: skip
    g.data.schedules.append(PaymentSchedule(
        "sch_cargo_leasing", client.id, "Лизинг 10-го числа — Лизинг-Колесо", acc.id, leasing.id, D("1180.00"), "BYN",
        "Лизинговый платёж по договору № ЛК-204 от 06.03.2023. В т. ч. НДС 20 %", {"kind": "monthly", "day": 10},
        next_monthly(t + timedelta(days=1), 10), "active", created_at=t - timedelta(days=210)))  # fmt: skip

    book = _Book(g, client, acc, start, rng)
    for month in book.months():
        y, m = month.year, month.month
        prev = add_months(month, -1)
        book.plan(next_business_day(on_day(y, m, 10)), lambda d, mo=month: book.pay(
            d, leasing, D("1180.00"),
            f"Лизинговый платёж по договору № ЛК-204 от 06.03.2023 за {month_name(mo)}. "
            f"В т. ч. НДС 20 % — {format_money(vat_of(D('1180.00')))}"), 1)  # fmt: skip
        book.plan(next_business_day(on_day(y, m, 5)), lambda d, mo=month: book.pay(
            d, yard, D("260.00"), f"Аренда места на стоянке по договору № 17-С за {month_name(mo)}. Без НДС",
            category="rent"), 1)  # fmt: skip
        book.invoice_paid(net, next_business_day(on_day(y, m, 11)), f"Р-{prev:%y%m}", "58.40",
                          f"Связь и навигация за {month_name(prev)}", "мес.", category="other", vat=False)  # fmt: skip
        book.invoice_paid(books, next_business_day(on_day(y, m, 13)), f"ПЛ-{prev:%y%m}", "190.00",
                          f"Ведение учёта за {month_name(prev)}", "мес.", category="other", vat=False)  # fmt: skip
        for k, day in enumerate((3, 9, 16, 23, 27), start=1):
            book.invoice_paid(fuel, next_business_day(on_day(y, m, day)), f"ДД-{month:%y%m}{k}",
                              q(D(rng.randint(61000, 94000)) / 100), "Дизельное топливо", "л")  # fmt: skip
        if month.month % 2 == 0:
            book.invoice_paid(repair, next_business_day(on_day(y, m, 20)), f"РБ-{month:%m}",
                              q(D(rng.randint(24000, 52000)) / 100), "Ремонт и обслуживание тягача", "заказ",
                              vat=False)  # fmt: skip
        for _ in range(rng.randint(2, 4)):
            book.card_row(on_day(y, m, rng.randint(1, 28)), card, "Орша", "АЗС «Дорожная»", "5541", 5200, 11800)
        for _ in range(rng.randint(2, 3)):
            book.card_row(on_day(y, m, rng.randint(1, 28)), card, "Бобруйск", "Столовая «Обед»", "5812", 900, 2400)
        book.card_row(on_day(y, m, rng.randint(6, 26)), card, "Витебск", "Мотель «Стоянка 88»", "7011", 5500, 9800)
        book.card_row(on_day(y, m, 4), card, "Могилёв", "Мобильная связь «Сотка»", "4814", 3900, 3900)
    book.invoice_paid(tires, prev_business_day(t - timedelta(days=128)), "ШП-77", "2460.00", "Шины грузовые", "шт.")
    book.customer(sklad, [230, 214, 198, 182, 166, 150, 134, 118, 102, 86, 70, 54, 38, 22, 8],
                  ["3680.00", "3700.00", "3760.00", "3630.00", "3870.00", "3810.00", "3740.00", "3930.00", "3790.00",
                   "3660.00", "3840.00", "3900.00", "3770.00", "3980.00", "3720.00"], "Перевозка грузов по заявкам",
                  "ГП")  # fmt: skip
    book.customer(mebel, [235, 206, 176, 146, 116, 88, 58, 29],
                  ["2430.00", "2540.00", "2490.00", "2610.00", "2580.00", "2520.00", "2650.00", "2590.00"],
                  "Доставка дверей заказчикам", "ГП")  # fmt: skip
    book.customer(north, [221, 191, 160, 129, 97, 64, 33], ["2870.00", "2980.00", "3050.00", "2890.00", "3110.00", "2940.00", "3030.00"],
                  "Междугородняя перевозка", "ГП")  # fmt: skip
    book.monthly_money(imns, fszn, own_card, employees, [1500, 1700, 1800, 2000], "223.60", "602.00",
                       ["1060.00", "1125.00", "1090.00"], "1180.00")  # fmt: skip

    # --- кредит на ремонт тягача: выдан до начала истории, в выписке — ежемесячные платежи 14-го числа ---
    opened = next_business_day(start - timedelta(days=35))
    first = add_months(opened, 1)
    loan = Loan("loan_cargo_1", client.id, acc.id, "Кредит на ремонт тягача", "КР-231/26", D("9000.00"), D("15.5"), 18,
                opened, on_day(first.year, first.month, 14), D("300.00"))  # fmt: skip
    g.data.loans.append(loan)
    for row in ml.loan_schedule(loan.principal, loan.rate, loan.term_months, loan.first_due):
        if row.due >= t:
            break
        loan.paid += 1
        book.plan(row.due, lambda d, r=row: g.tx(
            client, acc, g.at(d, 9, 5), "debit", r.payment,
            f"Погашение кредита по договору № {loan.contract}: основной долг {format_money(r.principal)}, "
            f"проценты {format_money(r.interest)}", "loan", cp_name=g.bank_name), 0)  # fmt: skip

    # --- валютный счёт: две покупки евро на поездки ---
    for n, (ago, amount) in enumerate(((101, "400.00"), (44, "240.00")), start=1):
        byn_sum = q(D(amount) * D("3.4900"))

        def _fx(d: date, a=amount, s=byn_sum, k=n) -> None:
            doc = g.document(client, acc, d, doc_type="fx_order", amount=s, category="fx",
                             payee=("Покупка валюты", client.unp, eur.iban, "XUCBBY2X"),
                             purpose=f"Покупка {format_money(D(a), 'EUR')} по курсу банка 3,4900 по заявке № {k}")  # fmt: skip
            g.tx(client, eur, doc.executed_at, "credit", D(a), f"Зачисление купленной валюты по заявке № {k}", "fx",
                 cp_name=g.bank_name, document_id=doc.id)  # fmt: skip

        book.plan(prev_business_day(t - timedelta(days=ago)), _fx)
    book.run()

    draft = book.pay(t - timedelta(days=2), repair, D("310.00"), "Замена тормозных колодок по заказу № РБ-61. Без НДС",
                     status="DRAFT")  # fmt: skip
    g.label("@cargo_doc_draft", draft.id)
    book.unpaid(fuel, "@cargo_inv_fuel", f"ДД-{t:%y%m}9", t - timedelta(days=3), friday, "872.50", "Дизельное топливо", "л")
    book.unpaid(tires, "@cargo_inv_tires", "ШП-93", t - timedelta(days=5), friday + timedelta(days=4), "1640.00",
                "Шины грузовые, две штуки", "шт.")  # fmt: skip
    book.unpaid(yard, "@cargo_inv_yard", f"АД-{t:%y%m}", t - timedelta(days=2), friday + timedelta(days=6), "260.00",
                f"Место на стоянке за {month_name(add_months(t, 1))}", "мес.", vat=False)  # fmt: skip
    book.owes(sklad, "@cargo_out_sklad", t - timedelta(days=18), t - timedelta(days=6), "2480.00",
              "Перевозка грузов по заявкам", "ГП")  # fmt: skip
    book.owes(north, "@cargo_out_north", t - timedelta(days=4), t + timedelta(days=10), "2070.00",
              "Междугородняя перевозка", "ГП")  # fmt: skip
    book.finish(CARGO_BYN, employees)
    _fit_opening(g.data, eur, CARGO_EUR)
