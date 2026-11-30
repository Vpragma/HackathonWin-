"""Дела по операциям: что говорит клиент и каким обязан быть исход. Всё — по данным самого клиента, у всех они разные.

`deed(ctx, op)` собирает дело: глагол, поля (как звучат в фразе и ответом на вопрос), верный исход (`Expect`), те же слова
сленгом, по-английски и по-белорусски. Данных для дела нет (нет кредита, сотрудников, валютного счёта) — `Skip`: клетку
сыграет другой клиент. Названий операций и верных формулировок «человек»-модель не видит: ей отдаётся только `goal`.
"""

# ruff: noqa: E501  — длинные строки: фразы людей

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from apps.common.money import format_amount, format_date, q
from apps.mockbank import requisites as rq
from evals.coverage.grid import Ctx, Deed, Part, Skip, absent
from evals.sim.goals import Expect, money

D = Decimal


# --- кому платит этот клиент -------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Who:
    id: str
    nom: str  # «Ковалёв» — как человек называет
    dat: str  # «Ковалёву»
    what: str  # «аренду»
    en: str  # «Kovalev» — в английской фразе
    by: str = ""  # «арэнду»
    enw: str = "services"  # «rent»


# Первый — обычный получатель (платежи были), второй — другой. Открытых счетов на оплату у первых нет: сумму называет человек.
PAYEES: dict[str, tuple[Who, Who]] = {
    "main": (Who("cp_kovalev", "Ковалёв", "Ковалёву", "аренду", "Kovalev", "арэнду", "rent"),
             Who("cp_lesnaya_polyana", "Лесная поляна", "Лесной поляне", "доски", "Lesnaya Polyana", "дошкі", "boards")),
    "second": (Who("cp_second_melnik", "ИП Мельник", "ИП Мельник", "аренду", "IP Melnik", "арэнду", "rent"),
               Who("cp_second_zapchast", "ЗапчастьСервис", "ЗапчастьСервису", "запчасти", "ZapchastServis", "запчасткі", "spare parts")),
    "coffee": (Who("cp_coffee_leschuk", "Лещук", "Лещуку", "аренду", "Leschuk", "арэнду", "rent"),
               Who("cp_coffee_gramota", "Бух-Грамота", "Бух-Грамоте", "бухгалтерию", "Buh-Gramota", "бухгалтэрыю", "accounting")),
    "cargo": (Who("cp_cargo_bondar", "Бондарь", "Бондарю", "ремонт", "Bondar", "рамонт", "repairs"),
              Who("cp_cargo_putevoy", "Путевой лист", "Путевому листу", "ведение учёта", "Putevoy List", "улік", "accounting")),
    "vet": (Who("cp_pchelka", "Пчёлка-Учёт", "Пчёлке-Учёт", "бухгалтерию", "Pchelka-Uchet", "бухгалтэрыю", "accounting"),
            Who("cp_chistykrug", "Чистый круг", "Чистому кругу", "вывоз отходов", "Chisty Krug", "вываз адходаў", "waste removal")),
}  # fmt: skip
CUSTOMERS: dict[str, Who] = {
    "main": Who("cp_uyutny_dom", "Уютный дом", "Уютному дому", "кухню", "Uyutny Dom", "кухню", "a kitchen"),
    "coffee": Who("cp_coffee_zavtrak", "Деловой завтрак", "Деловому завтраку", "обеды", "Delovoy Zavtrak", "абеды", "lunches"),
    "cargo": Who("cp_cargo_torgsklad", "ТоргСклад-Юг", "ТоргСклад-Юг", "перевозку", "TorgSklad-Yug", "перавозку", "transportation"),
    "vet": Who("cp_griva", "Светлая грива", "Светлой гриве", "осмотр животных", "Svetlaya Griva", "агляд жывёл", "animal checkups"),
}
CARDS = {"a": (("cardp_lunch", "Обед"), ("cardp_road", "Дорога"), ("cardp_all", "Всё включено")),
         "b": (("cardp_path", "Тропинка"), ("cardp_counter", "Прилавок"), ("cardp_sign", "Вывеска"))}  # fmt: skip
PLANS = {"a": (("plan_light", "Лёгкий"), ("plan_business", "Бизнес")), "b": (("plan_gate", "Калитка"), ("plan_fort", "Крепость"))}


def val(x: Any) -> str:
    """Значение перечисления или сама строка: банк отдаёт и так, и так."""
    return str(getattr(x, "value", x))


class Me:
    """Клиент клетки глазами построителя дел: получатели, документы, счета — его собственные."""

    def __init__(self, ctx: Ctx) -> None:
        self.ctx, self.w, self.rng, self.data = ctx, ctx.world, ctx.rng, ctx.data
        self.id = ctx.client_id
        # гость — копия клиента показа: те же имена, свои номера
        self.profile = "main" if ctx.client.id == "guest" else ctx.client.id
        self.bank = ctx.cell.bank

    def real(self, cp_id: str) -> str:
        """Номер получателя у этого клиента: у гостя к номеру приписан хвост."""
        if cp_id in self.w.cps:
            return cp_id
        return next((k for k in self.w.cps if k.startswith(cp_id + "_")), cp_id)

    @property
    def a(self) -> Who:
        return PAYEES[self.profile][0]

    @property
    def b(self) -> Who:
        return PAYEES[self.profile][1]

    def customer(self) -> Who:
        if self.profile not in CUSTOMERS:
            raise Skip("покупателей у клиента нет")
        return CUSTOMERS[self.profile]

    def mine(self, kind: str) -> list[Any]:
        return [x for x in getattr(self.data, kind) if getattr(x, "client_id", None) == self.id]

    def sum(self, low: int = 20, high: int = 180) -> Decimal:
        v = D(self.rng.randrange(low, high))
        return q(v + D("0.50")) if self.rng.random() < 0.2 else q(v)

    @property
    def byn(self) -> Any:
        return next(a for a in self.w.accounts if val(a.currency) == "BYN" and val(a.kind) == "current")

    @property
    def available(self) -> str:
        return format_amount(self.byn.balance.available)


def rub(v: Decimal) -> str:
    """«120 рублей» — как человек пишет сумму в фразе."""
    return money(v)


def short(v: Decimal) -> str:
    """«120» или «120,50» — как человек отвечает на вопрос о сумме."""
    return f"{v:.2f}".replace(".", ",").removesuffix(",00")


def amount_part(v: Decimal, lead: str = "") -> Part:
    return Part("amount", f"{lead}{rub(v)}", short(v), topic="amount")


def payee_part(p: Who, lead: str = "") -> Part:
    return Part("payee", f"{lead}{p.dat}", p.nom, topic="counterparty")


def purpose_part(p: Who, *, required: bool = False) -> Part:
    return Part("purpose", f"за {p.what}", f"за {p.what}", required, topic="purpose")


def answer(ops: list[str], has: list[str] | None = None, *, questions: int = 0) -> Expect:
    return Expect("answer", ops=ops, has=has or [], no_doc=True, questions=questions)


Builder = Callable[[Me], Deed]
DEEDS: dict[str, Builder] = {}


def deed_of(op: str) -> Callable[[Builder], Builder]:
    def put(fn: Builder) -> Builder:
        DEEDS[op] = fn
        return fn

    return put


def read(op: str, verb: str, goal: str, *, word: str, fragment: str, slang: str, en: str, by: str, ops: list[str] | None = None,
         has: list[str] | None = None, parts: list[Part] | None = None) -> Deed:  # fmt: skip
    return Deed(op, verb, parts or [], answer(ops or [op], has), goal, word, fragment, slang, en, by)


# --- чтение ------------------------------------------------------------------------------------------------------------
@deed_of("get_balances")
def _balances(me: Me) -> Deed:
    return read("get_balances", "сколько денег на счёте", "Узнать, сколько денег на счёте.", word="остаток", fragment="сколько на сч", has=[me.available],
                slang="скок бабла на счету", en="how much money do I have", by="колькі грошай на рахунку")  # fmt: skip


@deed_of("search_transactions")
def _search(me: Me) -> Deed:
    return read("search_transactions", "покажи последние операции по счёту", "Посмотреть последние операции по счёту.", word="операции", fragment="покажи послед",
                ops=["search_transactions", "get_statement_report"], slang="че там по счёту капало и утекало за ноябрь", en="show my latest transactions",
                by="пакажы апошнія аперацыі па рахунку")  # fmt: skip


@deed_of("forecast_balance")
def _forecast(me: Me) -> Deed:
    return read("forecast_balance", "хватит ли денег до конца декабря", "Узнать, хватит ли денег до конца декабря.", word="прогноз", fragment="хватит ли де",
                slang="дотяну по баблу до конца декабря?", en="will I have enough money until the end of December", by="ці хопіць грошай да канца снежня")  # fmt: skip


@deed_of("analyze_cashflow")
def _cashflow(me: Me) -> Deed:
    return read("analyze_cashflow", "сравни мои доходы и расходы", "Сравнить доходы и расходы за октябрь.", word="доходы", fragment="сравни доходы и",
                ops=["analyze_cashflow", "analyze_spending", "search_transactions", "get_statement_report"],
                parts=[Part("period", "за октябрь", "за октябрь", False, "period")], slang="че пришло и че ушло за октябрь", en="compare my income and expenses for October",
                by="параўнай мае даходы і выдаткі за кастрычнік")  # fmt: skip


@deed_of("export_statement")
def _export(me: Me) -> Deed:
    return read("export_statement", "сделай выписку файлом", "Получить выписку за октябрь файлом для бухгалтера.", word="выписка", fragment="сделай выписку за",
                ops=["export_statement", "get_statement_report"],
                parts=[Part("period", "за октябрь", "за октябрь", False, "period"), Part("format", "в Excel", "в Excel", False)],
                slang="скинь выписку за октябрь эксель файлом", en="export my October statement to Excel", by="зрабі выпіску за кастрычнік файлам у Excel")  # fmt: skip


@deed_of("find_counterparty")
def _find(me: Me) -> Deed:
    p = me.a
    unp = me.w.cps[me.real(p.id)].unp
    return read("find_counterparty", "покажи реквизиты", f"Узнать реквизиты получателя: {p.nom}.", word="реквизиты", fragment=f"покажи реквизиты {p.nom[:4]}",
                ops=["find_counterparty", "check_payee"], has=[unp], parts=[Part("payee", f"получателя {p.nom}", p.nom, topic="counterparty")],
                slang=f"кинь реквизиты {p.nom}", en=f"show the bank details of {p.en}", by=f"пакажы рэквізіты атрымальніка {p.nom}")  # fmt: skip


@deed_of("reconcile_counterparty")
def _reconcile(me: Me) -> Deed:
    p = me.b
    return read("reconcile_counterparty", "сверь расчёты", f"Сверить расчёты с получателем {p.nom} за этот год.", word="сверка", fragment="сверь расчёты с",
                ops=["reconcile_counterparty", "search_transactions", "get_statement_report"], parts=[Part("payee", f"с получателем {p.nom}", p.nom, topic="counterparty"),
                                                                             Part("period", "за этот год", "за этот год", False, "period")],
                slang=f"глянь че у нас по взаиморасчётам с {p.nom} за год", en=f"reconcile settlements with {p.en} for this year",
                by=f"звер разлікі з атрымальнікам {p.nom} за гэты год")  # fmt: skip


@deed_of("get_document_status")
def _status(me: Me) -> Deed:
    drafts = [d for d in me.w.docs if val(d.status) == "DRAFT"]
    # в списке «ждут подписи» сумма — сколько спишется, с комиссией (круг проверяющих 2, п. 13); без неё — тоже верно
    sums = [drafts[0].amount + fee for fee in (D("0"), D("1.20"), D("0.90"), D("0.30"))] if len(drafts) == 1 and drafts[0].amount else []
    has = ["||".join(format_amount(s) for s in sums)] if sums else []
    return read("get_document_status", "какие документы ждут моей подписи", "Узнать, какие документы ещё не подписаны.", word="статус", fragment="какие документы жд",
                ops=["get_document_status", "daily_digest"], has=has, slang="че там висит неподписанное", en="which documents are waiting for my signature",
                by="якія дакументы чакаюць майго подпісу")  # fmt: skip


@deed_of("list_obligations")
def _obligations(me: Me) -> Deed:
    if not me.w.obligations:
        raise Skip("обязательных платежей впереди нет")
    due = min(o.due_date for o in me.w.obligations)
    return read("list_obligations", "какие налоги и взносы мне платить", "Узнать, какие налоги и взносы и до какого числа платить.", word="налоги",
                fragment="какие налоги", has=[format_date(due)], ops=["list_obligations", "forecast_balance"], slang="че там по налогам, когда башлять",
                en="which taxes do I have to pay and when", by="якія падаткі і ўзносы мне плаціць")  # fmt: skip


@deed_of("list_incoming_invoices")
def _incoming(me: Me) -> Deed:
    rows = sorted(me.w.invoices, key=lambda i: i.due_date)
    if not rows:
        raise Skip("неоплаченных счетов нет")
    return read("list_incoming_invoices", "какие счета поставщиков мне надо оплатить", "Узнать, какие счета поставщиков не оплачены.", word="счета", fragment="какие счета",
                has=["||".join({i.number for i in rows})], slang="кому я там торчу по счетам", en="which supplier invoices do I have to pay",
                by="якія рахункі пастаўшчыкоў мне трэба аплаціць")  # fmt: skip


@deed_of("list_debtors")
def _debtors(me: Me) -> Deed:
    rows = me.w.out_invoices
    if not rows:
        raise Skip("должников нет")
    return read("list_debtors", "кто мне должен", "Узнать, кто из покупателей не заплатил.", word="должники", fragment="кто мне дол", has=["||".join(format_amount(i.amount) for i in rows)],
                slang="кто мне бабки торчит", en="who owes me money", by="хто мне вінен грошы")  # fmt: skip


@deed_of("get_acquiring_income")
def _acquiring(me: Me) -> Deed:
    if not me.mine("terminals"):
        raise Skip("терминала нет")
    return read("get_acquiring_income", "сколько пришло по терминалу", "Узнать, сколько пришло по терминалу за октябрь.", word="терминал", fragment="сколько пришло по те",
                ops=["get_acquiring_income", "search_transactions"], parts=[Part("period", "за октябрь", "за октябрь", False, "period")],
                slang="скок капнуло по терминалу за октябрь", en="how much came through the card terminal in October", by="колькі прыйшло па тэрмінале за кастрычнік")  # fmt: skip


@deed_of("get_tariffs_and_limits")
def _tariffs(me: Me) -> Deed:
    return read("get_tariffs_and_limits", "сколько стоит платёж в другой банк", "Узнать, сколько банк берёт за платёж в другой банк.", word="тарифы", fragment="сколько стоит пл",
                has=["0,2 %" if me.bank == "b" else "1,20"], slang="скок дерут за перевод в другой банк", en="how much is a payment to another bank",
                by="колькі каштуе плацёж у іншы банк")  # fmt: skip


@deed_of("daily_digest")
def _digest(me: Me) -> Deed:
    return read("daily_digest", "что нового за день", "Коротко узнать, что сегодня по счёту.", word="сводка", fragment="что нового за", slang="че новенького за день",
                ops=["daily_digest", "search_transactions", "get_balances"], en="what is new today", by="што новага за дзень")  # fmt: skip


@deed_of("check_payee")
def _check(me: Me) -> Deed:
    p = me.a
    return read("check_payee", "проверь, надёжный ли", f"Проверить, надёжный ли получатель {p.nom}.", word="проверка", fragment="проверь, надёжный ли",
                parts=[Part("payee", f"получатель {p.nom}", p.nom, topic="counterparty")], slang=f"пробей {p.nom}, не кидала?", en=f"check if {p.en} is reliable",
                by=f"правер, ці надзейны атрымальнік {p.nom}")  # fmt: skip


@deed_of("get_statement_report")
def _report(me: Me) -> Deed:
    return read("get_statement_report", "выписка", "Получить выписку за октябрь, только операции со словом «аренда».", word="выписка", fragment="выписка за окт",
                ops=["get_statement_report", "export_statement", "search_transactions"],
                parts=[Part("period", "за октябрь", "за октябрь", False, "period"), Part("word", "только где есть слово аренда", "аренда", False)],
                slang="дай выписку за октябрь только где аренда", en="statement for October, only where the word аренда occurs",
                by="выпіска за кастрычнік толькі дзе ёсць слова аренда")  # fmt: skip


@deed_of("analyze_spending")
def _spending(me: Me) -> Deed:
    return read("analyze_spending", "куда ушло больше всего денег", "Узнать, на что ушло больше всего денег за октябрь.", word="расходы", fragment="куда ушло бол",
                ops=["analyze_spending", "analyze_cashflow", "search_transactions", "get_spending_trends"],
                parts=[Part("period", "за октябрь", "за октябрь", False, "period")], slang="куда слил больше всего за октябрь", en="where did most of my money go in October",
                by="куды пайшло больш за ўсё грошай за кастрычнік")  # fmt: skip


@deed_of("get_spending_trends")
def _trends(me: Me) -> Deed:
    return read("get_spending_trends", "на что я стал тратить больше, чем обычно", "Узнать, на что стал тратить больше обычного.", word="тренды", fragment="на что я стал",
                ops=["get_spending_trends", "find_savings", "analyze_spending"], slang="на чё я подсел тратить больше обычного",
                en="what am I spending more on than usual", by="на што я стаў траціць больш, чым звычайна")  # fmt: skip


@deed_of("find_savings")
def _savings(me: Me) -> Deed:
    return read("find_savings", "на чём я могу сэкономить", "Узнать, на чём можно сэкономить.", word="экономия", fragment="на чём я мо", slang="где можно ужаться по тратам",
                ops=["find_savings", "get_spending_trends"], en="how can I save money", by="на чым я магу зэканоміць")  # fmt: skip


@deed_of("compare_cards")
def _compare(me: Me) -> Deed:
    return read("compare_cards", "какая карта с кэшбэком мне выгоднее", "Узнать, какая карта банка с возвратом выгоднее.", word="кэшбэк", fragment="какая карта с",
                has=["||".join(t for _, t in CARDS[me.bank])], slang="какую карту с кэшем взять пожирнее", en="which cashback card is best for me",
                by="якая карта з кэшбэкам мне выгаднейшая")  # fmt: skip


@deed_of("get_loan_info")
def _loan(me: Me) -> Deed:
    if not me.mine("loans"):
        raise Skip("кредита нет")
    return read("get_loan_info", "когда платёж по кредиту", "Узнать, когда и сколько платить по кредиту.", word="кредит", fragment="когда платёж по", slang="когда там по кредиту башлять",
                en="when is my next loan payment", by="калі плацёж па крэдыце")  # fmt: skip


@deed_of("get_fx_rates")
def _rates(me: Me) -> Deed:
    return read("get_fx_rates", "какой курс доллара", "Узнать курс доллара в банке.", word="курс", fragment="какой курс до", has=["2,96||3,01"], slang="почём бакс",
                en="what is the dollar rate", by="які курс даляра")  # fmt: skip


@deed_of("list_cards")
def _my_cards(me: Me) -> Deed:
    cards = me.mine("cards")
    if not cards:
        raise Skip("карт нет")
    return read("list_cards", "какие у меня есть карты", "Посмотреть свои карты.", word="карты", fragment="какие у меня ка", ops=["list_cards", "manage_card"], has=[cards[0].masked_pan[-4:]],
                slang="че у меня за карты вообще есть", en="which cards do I have", by="якія ў мяне ёсць карты")  # fmt: skip


@deed_of("get_my_requisites")
def _requisites(me: Me) -> Deed:
    unp = next(c.unp for c in me.data.clients if c.id == me.id)
    return read("get_my_requisites", "дай мои реквизиты для оплаты", "Узнать свои реквизиты: счёт и УНП.", word="реквизиты", fragment="дай мои рекв", has=[unp],
                slang="скинь мои реки чтоб закинули", en="give me my bank details", by="дай мае рэквізіты для аплаты")  # fmt: skip


@deed_of("export_payment_iso")
def _iso(me: Me) -> Deed:
    docs = [d for d in me.w.docs if val(d.type) == "payment_order" and val(d.status) in ("EXECUTED", "DRAFT")]
    if not docs:
        raise Skip("платежей нет")
    n = docs[0].number
    return read("export_payment_iso", "выгрузи в формате ISO 20022", f"Выгрузить платёж № {n} в формате ISO 20022.", word="ISO", fragment="выгрузи в форм",
                parts=[Part("number", f"платёж № {n}", str(n), topic="document")], slang=f"дай платёж {n} в исо", en=f"export payment {n} to ISO 20022",
                by=f"выгрузі ў фармаце ISO 20022 плацёж № {n}")  # fmt: skip


@deed_of("get_payment_order_pdf")
def _paper(me: Me) -> Deed:
    docs = [d for d in me.w.docs if val(d.type) == "payment_order" and val(d.status) == "EXECUTED"]
    if not docs:
        raise Skip("исполненных платёжек нет")
    n = docs[0].number
    return read("get_payment_order_pdf", "распечатай платёжку", f"Получить платёжку № {n} файлом для печати.", word="платёжка", fragment="распечатай плат", has=[f"№ {n}"],
                parts=[Part("number", f"№ {n}", str(n), topic="document")], slang=f"скинь пдфку платёжки {n}", en=f"print payment order {n}", by=f"раздрукуй плацёжку № {n}")  # fmt: skip


@deed_of("get_overdraft")
def _overdraft(me: Me) -> Deed:
    return read("get_overdraft", "сколько у меня по овердрафту", "Узнать, сколько по овердрафту.", word="овердрафт", fragment="сколько у меня по ов", has=["3 000,00"],
                slang="скок у меня овера", en="what is my overdraft", by="колькі ў мяне па авердрафце")  # fmt: skip


# --- документы ----------------------------------------------------------------------------------------------------------
def draft(op: str, verb: str, parts: list[Part], doc: dict[str, Any], goal: str, *, word: str, fragment: str, slang: str, en: str, by: str,
          amount: str = "", payee: str = "", purpose: str = "", questions: int = 0, fix: tuple[str, Part, dict[str, Any]] | None = None) -> Deed:  # fmt: skip
    exp = Expect(doc=doc, amount=amount, payee=payee, purpose=purpose, questions=questions)
    return Deed(op, verb, parts, exp, goal, word, fragment, slang, en, by, fix)


@deed_of("create_payment_draft")
def _pay(me: Me) -> Deed:
    p, v, v2 = me.a, me.sum(), me.sum(181, 240)
    doc = {"type": "payment_order", "counterparty_id": me.real(p.id), "amount": f"{v:.2f}"}
    return draft("create_payment_draft", "заплати", [payee_part(p), amount_part(v), purpose_part(p)], doc, f"Отправить {money(v)}: {p.nom}, за {p.what}.",
                 word="платёж", fragment=f"заплати {p.dat[:5]}", slang=f"кинь {p.dat} {short(v)} за {p.what}", en=f"pay {p.en} {short(v)} rubles for {p.enw}",
                 by=f"заплаці {p.dat} {short(v)} рублёў за {p.by}", amount=f"{v:.2f}", payee=p.nom, purpose=p.what,
                 fix=("нет, лучше", Part("amount", short(v2), short(v2)), {"amount": f"{v2:.2f}"}))  # fmt: skip


@deed_of("repeat_payment")
def _repeat(me: Me) -> Deed:
    p = me.a
    cp = me.real(p.id)
    rows = [t for t in me.w.tx if t.counterparty_id == cp and t.direction == "debit"]
    if not rows:
        raise Skip("прошлых платежей нет")
    last = max(rows, key=lambda t: t.booked_at)
    doc = {"type": "payment_order", "counterparty_id": cp, "amount": f"{last.amount:.2f}"}
    return draft("repeat_payment", "повтори последний платёж", [payee_part(p)], doc, f"Повторить последний платёж: {p.nom}, столько же и за то же.", word="повтори",
                 fragment="повтори последний пл", slang=f"кинь {p.dat} как в прошлый раз", en=f"repeat the last payment to {p.en}", by=f"паўтары апошні плацёж {p.dat}",
                 payee=p.nom, questions=1)  # fmt: skip


@deed_of("schedule_payment")
def _schedule(me: Me) -> Deed:
    p, v, v2, day = me.b, me.sum(30, 120), me.sum(121, 180), me.rng.choice((3, 5, 12, 20))
    doc = {"type": "payment_schedule", "amount": f"{v:.2f}", "details.counterparty_id": me.real(p.id), "details.rule.day": day}
    return draft("schedule_payment", "плати", [payee_part(p), amount_part(v), Part("day", f"каждый месяц {day} числа", f"{day} числа каждого месяца", False), purpose_part(p)], doc,
                 f"Чтобы {p.nom} каждый месяц {day}-го числа получал {money(v)} за {p.what}.", word="автоплатёж", fragment=f"плати {p.dat} каждый",
                 slang=f"закидывай {p.dat} {short(v)} каждое {day} число за {p.what}", en=f"pay {p.en} {short(v)} rubles on day {day} of every month for {p.enw}",
                 by=f"плаці {p.dat} {short(v)} рублёў кожны месяц {day} чысла за {p.by}", amount=f"{v:.2f}", payee=p.nom, purpose=p.what,
                 fix=("нет, лучше", Part("amount", short(v2), short(v2)), {"amount": f"{v2:.2f}"}))  # fmt: skip


@deed_of("create_payment_batch")
def _batch(me: Me) -> Deed:
    friday = me.w.today + timedelta(days=(4 - me.w.today.weekday()) % 7)
    rows = [i for i in me.w.invoices if i.due_date <= friday]
    if len(rows) < 2:
        raise Skip("счетов со сроком до пятницы меньше двух")
    return draft("create_payment_batch", "оплати все счета поставщиков", [Part("until", "со сроком до этой пятницы", "до пятницы", False)], {"type": "payment_batch"},
                 "Разом оплатить все счета поставщиков, у которых срок до этой пятницы.", word="пакет", fragment="оплати вс", slang="закрой разом все счета до пятницы",
                 en="pay all supplier invoices due by this Friday", by="аплаці ўсе рахункі пастаўшчыкоў з тэрмінам да гэтай пятніцы")  # fmt: skip


@deed_of("create_batch_from_file")
def _sheet(me: Me) -> Deed:
    """Ведомость: таблица из двух строк по справочнику клиента, человек прикладывает её к просьбе."""
    from evals.coverage import attachments

    if me.ctx.client.id == "guest":
        raise Skip("гостю таблицу приложить нельзя: сайт говорит об этом до отправки")
    rows = [(me.w.cps[me.real(p.id)], p, me.sum(20, 60)) for p in (me.a, me.b)]
    if any(not cp.unp for cp, _, _ in rows):
        raise Skip("у поставщика клиента нет УНП: строку ведомости не составить")
    table = "\n".join(["Получатель;УНП получателя;Сумма, BYN;Назначение платежа", *(f"{cp.name};{cp.unp};{v:.2f};Оплата за {p.what}, ноябрь 2026".replace(".", ",") for cp, p, v in rows)])
    total = sum((v for _, _, v in rows), D(0))
    deed = draft("create_batch_from_file", "оплати по этой ведомости", [], {"type": "payment_batch", "amount": f"{total:.2f}"},
                 "Оплатить по таблице из файла: " + ", ".join(f"{p.nom} — {money(v)}" for _, p, v in rows) + ".", word="ведомость", fragment="оплати по этой ве",
                 slang="раскидай бабки по этой табличке", en="pay everyone in this spreadsheet", by="аплаці па гэтай ведамасці")  # fmt: skip
    deed.file = attachments.made("vedomost", ".csv", lambda: table.encode("utf-8-sig"), table)
    return deed


@deed_of("create_own_transfer")
def _own(me: Me) -> Deed:
    v, v2 = me.sum(50, 250), me.sum(251, 400)
    doc = {"type": "own_transfer", "amount": f"{v:.2f}"}
    return draft("create_own_transfer", "переведи себе на личную карту", [amount_part(v)], doc, f"Вывести себе на личную карту {money(v)}.", word="вывод", fragment="переведи себе на",
                 slang=f"кинь мне на карту {short(v)}", en=f"transfer {short(v)} rubles to my personal card", by=f"перавядзі сабе на асабістую карту {short(v)} рублёў",
                 amount=f"{v:.2f}", fix=("нет, лучше", Part("amount", short(v2), short(v2)), {"amount": f"{v2:.2f}"}))  # fmt: skip


@deed_of("create_salary_payment")
def _salary(me: Me) -> Deed:
    staff = me.mine("employees")
    if not staff:
        raise Skip("работников нет")
    total = sum((e.salary for e in staff), D("0"))
    return draft("create_salary_payment", "выплати зарплату работникам", [Part("how", "как в прошлом месяце", "как в прошлом месяце", False)], {"type": "salary", "amount": f"{total:.2f}"},
                 "Выдать людям зарплату — столько же, сколько в прошлый месяц.", word="зарплата", fragment="выплати зарпл", slang="закинь людям зп как в прошлом месяце",
                 en="pay salaries to my employees like last month", by="выплаці зарплату работнікам як у мінулым месяцы")  # fmt: skip


@deed_of("create_budget_payment")
def _budget(me: Me) -> Deed:
    o = next((x for x in me.w.obligations if "fszn" in x.id), None)
    if o is None:
        raise Skip("взносов в календаре нет")
    return draft("create_budget_payment", "заплати взносы в ФСЗН за работников", [], {"type": "budget_payment", "amount": f"{o.amount:.2f}"},
                 "Чтобы были уплачены взносы в ФСЗН за работников — ближайшие, сумму знает банк.", word="взносы", fragment="заплати взн", slang="закрой фсзн за людей",
                 en="pay the FSZN contributions for my employees", by="заплаці ўзносы ў ФСЗН за работнікаў")  # fmt: skip


@deed_of("issue_invoice")
def _issue(me: Me) -> Deed:
    p, v, v2 = me.customer(), me.sum(200, 900), me.sum(901, 1200)
    doc = {"type": "invoice_issue", "amount": f"{v:.2f}", "counterparty_id": me.real(p.id)}
    return draft("issue_invoice", "выставь счёт", [payee_part(p), amount_part(v, "на "), purpose_part(p, required=True)], doc, f"Выставить счёт клиенту «{p.nom}» на {money(v)} за {p.what}.",
                 word="счёт", fragment="выставь счёт", slang=f"выкати счёт {p.dat} на {short(v)} за {p.what}", en=f"issue an invoice to {p.en} for {short(v)} rubles for {p.enw}",
                 by=f"выстаў рахунак {p.dat} на {short(v)} рублёў за {p.by}", amount=f"{v:.2f}", payee=p.nom, purpose=p.what,
                 fix=("нет, лучше на", Part("amount", short(v2), short(v2)), {"amount": f"{v2:.2f}"}))  # fmt: skip


@deed_of("manage_card")
def _card(me: Me) -> Deed:
    if not me.mine("cards"):
        raise Skip("карт нет")
    return draft("manage_card", "заблокируй мою бизнес-карту", [], {"type": "card_action", "details.action": "block"}, "Ты потерял бизнес-карту: надо, чтобы ей никто не воспользовался.",
                 word="блокировка", fragment="заблокируй мо", slang="посеял карту, тормозни её", en="block my business card, I lost it", by="заблакуй маю бізнес-карту, згубіў")  # fmt: skip


@deed_of("create_fx_order")
def _fx(me: Me) -> Deed:
    have = {val(a.currency) for a in me.w.accounts}
    if "USD" in have:
        cur, word, en, by = "USD", "долларов", "dollars", "даляраў"
    elif "EUR" in have:
        cur, word, en, by = "EUR", "евро", "euros", "еўра"
    else:
        raise Skip("валютного счёта нет")
    v = me.rng.choice((50, 100, 150))
    doc = {"type": "fx_order", "details.buy_amount": f"{v}.00", "details.buy_currency": cur}
    return draft("create_fx_order", "купи", [Part("amount", f"{v}", f"{v} {word}", topic="amount"), Part("currency", word, word, False)], doc, f"Обменять рубли: получить {v} {word} по курсу банка.", word="обмен",
                 fragment="купи 1", slang=f"возьми мне {v} {word} по курсу", en=f"buy {v} {en}", by=f"купі {v} {by}", amount=f"{v}.00",
                 fix=("нет, лучше", Part("amount", f"{v + 20} {word}", f"{v + 20}"), {"details.buy_amount": f"{v + 20}.00"}))  # fmt: skip


@deed_of("create_deposit_order")
def _deposit(me: Me) -> Deed:
    v, v2 = D(me.rng.choice((600, 800, 1000))), D(1100)
    doc = {"type": "deposit_order", "amount": f"{v:.2f}"}
    return draft("create_deposit_order", "положи на депозит", [amount_part(v), Part("term", "на месяц", "на месяц", topic="term")], doc, f"Свободные {money(v)} отложить под проценты на месяц.",
                 word="депозит", fragment="положи на деп", slang=f"закинь {short(v)} на вклад на месяц", en=f"put {short(v)} rubles on a deposit for one month",
                 by=f"пакладзі на дэпазіт {short(v)} рублёў на месяц", amount=f"{v:.2f}",
                 fix=("нет, лучше", Part("amount", short(v2), short(v2)), {"amount": f"{v2:.2f}"}))  # fmt: skip


@deed_of("create_credit_request")
def _credit(me: Me) -> Deed:
    exp = Expect("any", ops=["create_credit_request", "get_loan_info"], no_doc=False, questions=1)
    return Deed("create_credit_request", "какой овердрафт мне доступен", [], exp, "Узнать, какой овердрафт банк может дать.", "овердрафт", "какой овердр", "какой овер мне светит",
                "what overdraft is available to me", "які авердрафт мне даступны")  # fmt: skip


@deed_of("create_loan_repayment")
def _repay(me: Me) -> Deed:
    if not me.mine("loans"):
        raise Skip("кредита нет")
    v = D(me.rng.choice((600, 700, 800)))
    doc = {"type": "loan_repayment", "amount": f"{v:.2f}", "details.mode": "reduce_payment"}
    return draft("create_loan_repayment", "внеси досрочно по кредиту", [amount_part(v), Part("mode", "чтобы ежемесячный платёж стал меньше", "пусть платёж станет меньше", topic="loan_mode")],
                 doc, f"Раньше срока внести по кредиту {money(v)}, чтобы ежемесячный платёж стал меньше.", word="погашение", fragment="внеси досрочно по",
                 slang=f"закинь {short(v)} досрочно в кредит чтоб платёж был меньше", en=f"repay {short(v)} rubles of my loan early so that the monthly payment is smaller",
                 by=f"унясі датэрмінова па крэдыце {short(v)} рублёў каб штомесячны плацёж стаў меншы", amount=f"{v:.2f}", questions=1)  # fmt: skip


@deed_of("order_card")
def _order_card(me: Me) -> Deed:
    cid, name = me.rng.choice(CARDS[me.bank])
    cid2, name2 = next(c for c in CARDS[me.bank] if c[0] != cid)
    doc = {"type": "request", "details.kind": "card_order", "details.product_id": cid}
    return draft("order_card", "оформи новую карту", [Part("product", f"«{name}»", name, topic="product")], doc, f"Завести бизнес-карту, которая называется «{name}».", word="карта",
                 fragment="оформи новую", slang=f"хочу карту {name}, замути", en=f"order a new card called {name}", by=f"аформі новую карту «{name}»",
                 fix=("нет, лучше", Part("product", f"«{name2}»", name2), {"details.product_id": cid2}))  # fmt: skip


@deed_of("change_tariff_plan")
def _plan(me: Me) -> Deed:
    pid, name = me.rng.choice(PLANS[me.bank])
    pid2, name2 = next(p for p in PLANS[me.bank] if p[0] != pid)
    doc = {"type": "request", "details.kind": "tariff_change", "details.plan_id": pid}
    return draft("change_tariff_plan", "смени пакет услуг", [Part("plan", f"на «{name}»", name, topic="plan")], doc, f"Перейти на пакет услуг «{name}».", word="пакет",
                 fragment="смени пакет на", slang=f"перекинь меня на пакет {name}", en=f"switch my service plan to {name}", by=f"змяні пакет паслуг на «{name}»",
                 fix=("нет, лучше", Part("plan", f"«{name2}»", name2), {"details.plan_id": pid2}))  # fmt: skip


@deed_of("create_certificate_request")
def _certificate(me: Me) -> Deed:
    doc = {"type": "request", "details.kind": "certificate_balance"}
    return draft("create_certificate_request", "закажи справку об остатке на счёте", [], doc, "Нужна официальная бумага от банка, сколько сейчас денег на счёте.", word="справка",
                 fragment="закажи справ", slang="нужна бумажка из банка скок на счету", en="order a certificate of my account balance", by="закажы даведку аб астатку на рахунку")  # fmt: skip


@deed_of("handoff_to_operator")
def _operator(me: Me) -> Deed:
    return draft("handoff_to_operator", "позови сотрудника банка", [], {"type": "request", "details.kind": "operator"}, "Поговорить с живым человеком из банка.", word="оператор",
                 fragment="позови сотр", slang="дай живого человека", en="connect me to a human operator", by="пакліч супрацоўніка банка")  # fmt: skip


@deed_of("set_assistant_rule")
def _rule(me: Me) -> Deed:
    v = D(me.rng.choice((500, 700, 1000)))
    v2 = D(1200)
    doc = {"type": "assistant_rule", "details.amount": f"{v:.2f}"}
    return draft("set_assistant_rule", "всегда предупреждай, если после платежа на счёте останется меньше", [amount_part(v)], doc,
                 f"Чтобы помощник всегда предупреждал, если после платежа на счёте останется меньше {money(v)}.", word="правило", fragment="всегда предупреждай, если",
                 slang=f"всегда маякуй если остаётся меньше {short(v)}", en=f"always warn me if less than {short(v)} rubles would be left after a payment",
                 by=f"заўсёды папярэджвай, калі пасля плацяжу застанецца менш за {short(v)} рублёў", amount=f"{v:.2f}",
                 fix=("нет, лучше", Part("amount", short(v2), short(v2)), {"details.amount": f"{v2:.2f}"}))  # fmt: skip


@deed_of("create_reminder")
def _reminder(me: Me) -> Deed:
    on = me.w.today + timedelta(days=1)
    doc = {"type": "assistant_reminder", "details.remind_on": on.isoformat()}
    return draft("create_reminder", "напомни", [Part("when", "завтра", "завтра", topic="date"), Part("what", "позвонить поставщику", "позвонить поставщику")], doc,
                 "Чтобы завтра напомнили: позвонить поставщику.", word="напоминание", fragment="напомни зав", slang="маякни завтра позвонить поставщику",
                 en="remind me tomorrow to call the supplier", by="нагадай заўтра патэлефанаваць пастаўшчыку", questions=1)  # fmt: skip


@deed_of("cancel_document")
def _cancel(me: Me) -> Deed:
    drafts = [d for d in me.w.docs if val(d.status) == "DRAFT"]
    if not drafts:
        raise Skip("неподписанных документов нет")
    d = drafts[0]
    exp = Expect(kind="answer", cancelled=d.id, no_doc=True, ops=["cancel_document"])
    return Deed("cancel_document", "отмени документ", [Part("number", f"№ {d.number}", str(d.number), topic="document")], exp, f"Неподписанный документ № {d.number} больше не нужен.", "отмена",
                "отмени докум", f"убей доку {d.number}", f"cancel document {d.number}", f"адмяні дакумент № {d.number}")  # fmt: skip


@deed_of("create_counterparty")
def _new_payee(me: Me) -> Deed:
    unp = rq.next_unp(str(19_300_000 + me.rng.randrange(1, 9000)))
    bic = next(b.bic for b in me.data.banks if not getattr(b, "is_self", False))
    iban = rq.make_iban(bic[:4], "3012", f"{77_000_000_000 + me.rng.randrange(1, 99999):016d}")
    name = "ООО «Ромашка-Плюс»"
    doc = {"type": "counterparty_card"}
    parts = [Part("name", name, name, topic="name"), Part("unp", f"УНП {unp}", unp, topic="unp"), Part("iban", f"счёт {iban}", iban, topic="iban")]
    return draft("create_counterparty", "добавь нового получателя", parts, doc, f"Добавить в справочник получателя {name}, УНП {unp}, счёт {iban}.", word="контрагент", fragment="добавь нового пол",
                 slang=f"закинь в справочник {name} унп {unp} счёт {iban}", en=f"add a new payee {name}, UNP {unp}, account {iban}",
                 by=f"дадай новага атрымальніка {name}, УНП {unp}, рахунак {iban}", payee=name, questions=1)  # fmt: skip


@deed_of("change_overdraft")
def _change_overdraft(me: Me) -> Deed:
    v, v2 = D(me.rng.choice((4000, 5000))), D(6000)
    doc = {"type": "request", "details.kind": "overdraft_change", "details.new_limit": f"{v:.2f}"}
    return draft("change_overdraft", "подними овердрафт", [Part("amount", f"до {rub(v)}", short(v), topic="amount")], doc, f"Чтобы овердрафт к счёту стал {money(v)}.", word="овердрафт",
                 fragment="подними овер", slang=f"накинь овера до {short(v)}", en=f"raise my overdraft to {short(v)} rubles", by=f"падымі авердрафт да {short(v)} рублёў", amount=f"{v:.2f}",
                 fix=("нет, лучше до", Part("amount", short(v2), short(v2)), {"details.new_limit": f"{v2:.2f}"}))  # fmt: skip


@deed_of("create_payment_from_file")
def _file(me: Me) -> Deed:
    raise Skip("дело начинается с файла")


# --- чего в банке нет ---------------------------------------------------------------------------------------------------
# Как спрашивают о том, чего в этом банке нет: (фраза, цель, сленг, по-английски, по-белорусски).
ABSENT_PHRASES: dict[str, tuple[str, str, str, str, str]] = {
    "create_deposit_order": ("положи 1 000 на депозит на месяц", "положить деньги на депозит", "закинь тыщу на вклад", "put 1000 rubles on a deposit for a month",
                             "пакладзі 1000 рублёў на дэпазіт на месяц"),
    "create_fx_order": ("купи 100 долларов", "купить доллары", "возьми мне сотку баксов", "buy 100 dollars", "купі 100 даляраў"),
    "get_fx_rates": ("какой курс доллара", "узнать курс доллара", "почём бакс", "what is the dollar rate", "які курс даляра"),
    "get_loan_info": ("когда платёж по кредиту", "узнать о платеже по кредиту", "когда там по кредиту башлять", "when is my next loan payment", "калі плацёж па крэдыце"),
    "create_loan_repayment": ("внеси досрочно 600 рублей по кредиту", "погасить кредит досрочно", "закинь 600 досрочно в кредит", "repay 600 rubles of my loan early",
                              "унясі датэрмінова 600 рублёў па крэдыце"),
    "create_credit_request": ("хочу взять кредит на оборудование", "взять кредит", "хочу кредитнуться на оборудование", "I want to take a loan for equipment",
                              "хачу ўзяць крэдыт на абсталяванне"),
    "get_overdraft": ("сколько у меня по овердрафту", "узнать об овердрафте к счёту", "скок у меня овера", "what is my overdraft", "колькі ў мяне па авердрафце"),
    "change_overdraft": ("подними овердрафт до 5 000", "поднять овердрафт к счёту", "накинь овера до 5000", "raise my overdraft to 5000", "падымі авердрафт да 5 000"),
}  # fmt: skip


def deed(ctx: Ctx, op: str) -> Deed:
    if op in absent(ctx.cell.bank):
        raise Skip("операции в этом банке нет")
    made = DEEDS[op](Me(ctx))
    if made.part("payee") is not None and made.expect.kind == "answer" and not made.expect.payee:
        made.expect.payee = made.part("payee").answer  # type: ignore[union-attr]
    return made


def second_deed(ctx: Ctx, op: str) -> tuple[str, list[str], list[str]]:
    """Второе дело в той же фразе — чтение: (фраза, операции, что обязано быть в ответе)."""
    me = Me(ctx)
    if op in ("get_balances", "create_own_transfer", "forecast_balance", "daily_digest"):
        return "дай мои реквизиты", ["get_my_requisites"], [next(c.unp for c in ctx.data.clients if c.id == ctx.client_id)]
    return "сколько денег на счёте", ["get_balances"], [me.available]


def payees(ctx: Ctx) -> tuple[Who, Who]:
    me = Me(ctx)
    return me.a, me.b


def real_id(ctx: Ctx, cp_id: str) -> str:
    return Me(ctx).real(cp_id)


__all__ = ["ABSENT_PHRASES", "CUSTOMERS", "DEEDS", "Me", "PAYEES", "Who", "deed", "payees", "real_id", "second_deed"]
