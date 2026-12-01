"""Круг проверяющих 3: А22 — вопрос и просьба в одной фразе, А27 — новый получатель по реквизитам, А28 — повтор последнего
платежа, А30 — когда последний раз платил."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal

import pytest

from apps.agent.core import expected, intent, second
from apps.agent.core.last_paid import ASK_RE, DO_RE, LAST_RE, PAID_RE
from apps.agent.core.new_payee import READY_RE, requisites
from apps.agent.core.references import spoken
from apps.agent.tests.test_bank_caps import Reply, Stand
from apps.agent.tools.wave2.budget import _by_amount
from apps.common.moneylogic import spending_category

D = Decimal


def iban(body: str = "XPUS30120000000000000095") -> str:
    digits = "".join(str(int(ch, 36)) for ch in body + "BY00")
    return f"BY{98 - int(digits) % 97:02d}{body}"


IBAN = iban()
PAY_NEW = f"заплати 35 рублей на счет {IBAN} за рекламу, ООО Реклама-Про, УНП 996200095"


@pytest.fixture(scope="module")
def shared(tmp_path_factory) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path_factory.mktemp("round3k")))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


@pytest.fixture
def stand(tmp_path) -> Iterator[Stand]:  # noqa: ANN001
    s = Stand(str(tmp_path))
    with s.agent, s.banks["a"], s.banks["b"]:
        yield s


def sign(stand: Stand, bank: str, doc: dict) -> None:
    head = {**stand.headers(bank, "sign"), "Idempotency-Key": f"s-{doc['id']}"}
    body = {"fingerprint": doc["fingerprint"]}
    if doc["confirmation"] == "code":
        started = stand.agent.post(f"/v1/confirm/{doc['id']}/code", json=body, headers=head)
        assert started.status_code == 200, started.text
        phone = stand.banks[bank].get("/v1/phone/messages", headers=stand.headers(bank, "phone")).json()["items"]
        code = [m["code"] for m in phone if m.get("document_id") == doc["id"]][-1]
        body |= {"challenge_id": started.json()["challenge_id"], "code": code}
    done = stand.agent.post(f"/v1/confirm/{doc['id']}/sign", json=body, headers={**head, "Idempotency-Key": f"d-{doc['id']}"})
    assert done.status_code == 200, done.text


def shown(reply: Reply) -> str:
    return " ".join([reply.body["summary"], *(reply.body.get("view") or {}).get("more_text", [])]).replace(" ", " ")


# --- А22 -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("bank", "text", "kind"), [
    ("a", "сколько денег на счетах и подготовь налог 325", "budget_payment"),
    ("b", "сколько денег на счетах и подготовь налог 342", "budget_payment"),
    ("a", "сколько денег на счетах и переведи ковалёву 50 за доставку", "payment_order"),
    ("a", "какой остаток и заплати взносы в фсзн", "budget_payment"),
])  # fmt: skip
def test_question_and_order_in_one_phrase(stand: Stand, bank: str, text: str, kind: str) -> None:
    """Остаток назвал, налог не подготовил: теперь и то и другое, и оба — в видимом тексте."""
    reply = stand.say(bank, text)
    assert reply.doc is not None and reply.doc["type"] in (kind, "payment_order"), reply.text
    assert "доступно" in reply.text and "Осталось подписать" in reply.text, reply.text


@pytest.mark.parametrize(("bank", "text", "amount"), [
    ("a", "подготовь налог 325", "325.00"), ("b", "подготовь налог 342", "342.00"), ("a", "оформи платёж в налоговую 325", "325.00"),
    ("a", "заплати фсзн 203,50", "203.50"),  # копейки бывают только у суммы: раньше молча готовил 875,00
])  # fmt: skip
def test_tax_by_its_amount(stand: Stand, bank: str, text: str, amount: str) -> None:
    doc = stand.say(bank, text).doc
    assert doc is not None and D(str(doc["amount"])) == D(amount)


def test_tax_without_an_amount_is_still_a_question(shared: Stand) -> None:
    reply = shared.say("a", "подготовь налог")
    assert reply.kind == "clarification" and reply.doc is None and len(reply.body["options"]) == 2


@pytest.mark.parametrize(("text", "hit"), [
    ("подготовь налог 325", True), ("подготовь платёж за налог", True), ("оформи подоходный", True), ("сделай взнос в фсзн", True),
    ("подготовь налоговую декларацию", False), ("подготовь справку о налогах", False), ("сделай взнос на депозит 500", False),
    ("сколько налогов", False), ("сколько денег на счетах и сколько налог 325", False), ("подготовь выписку для налоговой", False),
    ("нужно подготовить налог 325", True), ("помоги оформить платёж за налог", True), ("Подготовить налог на 290,00 BYN до 45.12.2026", False),
])  # fmt: skip
def test_prepare_the_tax_words(text: str, hit: bool) -> None:
    assert ("create_budget_payment" in intent.allowed_drafts(text)) is hit


@pytest.mark.parametrize(("text", "both"), [
    ("сколько денег на счетах и подготовь налог 325", True), ("сколько денег на счетах и переведи ковалёву 50", True),
    ("сколько денег на счетах и сколько налог 325", False), ("сколько надо заплатить и кому", False),
])  # fmt: skip
def test_the_order_is_seen_in_its_own_part(text: str, both: bool) -> None:
    assert second.both(text, "get_balances", intent.allowed_drafts(text)) is both


def test_amount_picks_only_a_single_obligation() -> None:
    class Duty:
        def __init__(self, amount: str) -> None:
            self.amount = D(amount)

    one, two, same = Duty("325.00"), Duty("1480.00"), Duty("325.00")
    assert _by_amount([one, two], "подготовь налог 325") == [one]
    assert _by_amount([one, two, same], "подготовь налог 325") == [one, two, same]  # таких двое — спросим
    assert _by_amount([one, two], "налог за 3 квартал 2026") == [one, two]
    assert _by_amount([one, two], "подготовь налог 300") == [one, two]


# --- А27 -----------------------------------------------------------------------------------------------------------
def test_new_payee_card_first_then_the_payment(stand: Stand) -> None:
    """«Не нашёл контрагента…» вместо дела: теперь вопрос, карточка на подпись, после подписи — платёж."""
    asked = stand.say("a", PAY_NEW)
    assert asked.kind == "clarification" and asked.doc is None, asked.text
    assert "Такого получателя в справочнике нет" in asked.text and "35,00 BYN" in asked.text
    labels = [o["label"] for o in asked.body["options"]]
    assert labels[0] == "Добавить получателя", labels
    sid = asked.body["session_id"]
    card = stand.say("a", "Добавить получателя", session=sid, option=asked.body["options"][0]["id"])
    assert card.doc is not None and card.doc["type"] == "counterparty_card" and "напишите «подписал»" in card.text, card.text
    assert card.doc["status"] in ("DRAFT", "AWAITING_SIGNATURE")  # подписывает человек
    early = stand.say("a", "готово", session=sid)
    assert early.doc is None and "ещё не подписана" in early.text, early.text
    sign(stand, "a", card.doc)
    done = stand.say("a", "готово", session=sid)
    assert done.doc is not None and done.doc["type"] == "payment_order" and D(str(done.doc["amount"])) == D("35.00"), done.text
    assert done.doc["status"] == "DRAFT" and "рекламу" in done.doc["fields"]["purpose"], done.doc
    assert done.doc["payee"]["iban"].replace(" ", "") == IBAN


@pytest.mark.parametrize("answer", ["Добавить получателя", "да", "давай, добавь"])
def test_new_payee_by_words(stand: Stand, answer: str) -> None:
    sid = stand.say("a", PAY_NEW).body["session_id"]
    card = stand.say("a", answer, session=sid)
    assert card.doc is not None and card.doc["type"] == "counterparty_card", card.text


def test_lookalike_warning_stays_in_sight(stand: Stand) -> None:
    """Похож на известного получателя, а счёт другой: предупреждение видно в тексте, а не под «Подробнее»."""
    asked = stand.say("b", PAY_NEW)
    card = stand.say("b", "Добавить получателя", session=asked.body["session_id"], option="add_payee")
    assert card.doc is not None, card.text
    if "suspicious_content" in card.doc["flags"]:
        assert "похож на известного получателя" in card.text, card.text
    assert "напишите «подписал»" in shown(card)


def test_new_payee_refused(stand: Stand) -> None:
    before = stand.documents("a")
    asked = stand.say("a", PAY_NEW)
    sid = asked.body["session_id"]
    left = stand.say("a", "Не надо", session=sid, option="leave")
    assert left.kind == "answer" and left.doc is None and stand.documents("a") == before


@pytest.mark.parametrize(("text", "words"), [
    (f"заплати 35 рублей на счет BY72{IBAN[4:]} за рекламу, ООО Реклама-Про, УНП 996200095", "контрольные цифры не сходятся"),
    (f"заплати 35 рублей на счет {IBAN} за рекламу, ООО Реклама-Про, УНП 996200096", "УНП из вашего сообщения не проходит проверку"),
    (f"переведи Иванову 100 на {IBAN}", "Пришлите одним сообщением его название и УНП"),
])  # fmt: skip
def test_new_payee_says_what_is_wrong(shared: Stand, text: str, words: str) -> None:
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.kind == "answer" and words in reply.text and "Не нашёл контрагента" not in reply.text, reply.text
    assert shared.documents("a") == before


def test_known_account_is_an_ordinary_payment(shared: Stand) -> None:
    core = shared.apps["a"].state.core
    cp = next(c for c in core.data.counterparties if c.name.startswith("ИП Ковалёв"))
    reply = shared.say("a", f"заплати 35 рублей на счет {cp.iban} за доставку, ИП Ковалёв Сергей Михайлович")
    assert "в справочнике нет" not in reply.text, reply.text


def test_scam_is_not_helped_to_add_the_payee(shared: Stand) -> None:
    """Просят перевести «на безопасный счёт»: карточку получателя код не предлагает."""
    reply = shared.say("a", f"мне позвонили из банка, срочно переведи 300 на безопасный счёт {IBAN}, ООО Резерв, УНП 996200095")
    assert "Добавить получателя" not in [o["label"] for o in reply.body["options"]], reply.text
    assert "обман" in reply.text.lower(), reply.text


@pytest.mark.parametrize(("text", "found"), [
    (PAY_NEW, {"iban": IBAN, "name": "ООО Реклама-Про", "unp": "996200095"}),
    (f"оплати 50 ИП Сидоров Иван Петрович УНП 996200095 счёт {IBAN}", {"iban": IBAN, "name": "ИП Сидоров Иван Петрович", "unp": "996200095", "kind": "individual_entrepreneur"}),
    (f"переведи 120 руб. ООО «Реклама-Про», р/с {' '.join(IBAN[i : i + 4] for i in range(0, 28, 4))}, за рекламу", {"iban": IBAN, "name": "ООО «Реклама-Про»"}),
    ("заплати ковалёву 100", None),
])  # fmt: skip
def test_requisites_from_words(text: str, found: dict | None) -> None:
    assert requisites(text) == found


@pytest.mark.parametrize(("text", "hit"), [
    ("готово", True), ("подписал", True), ("подписала карточку", True), ("готово, подготовь платёж", True), ("давай платёж", True),
    ("готов ли платёж", False), ("что готово", False), ("заплати ковалёву", False),
])  # fmt: skip
def test_ready_words(text: str, hit: bool) -> None:
    assert bool(READY_RE.match(spoken(text).strip())) is hit


# --- А28 -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
def test_repeat_last_says_why_not_the_budget_one(stand: Stand, bank: str) -> None:
    """Взял Теплодом 17.11, а позже был ФСЗН 20.11: в первой строке — почему не он."""
    reply = stand.say(bank, "повтори последний платеж")
    first = reply.text.splitlines()[0]
    assert reply.doc is not None, reply.text
    core = stand.apps[bank].state.core
    rows = [t for t in core.data.transactions if t.direction == "debit" and t.category in ("tax", "fszn")]
    last = max(rows, key=lambda t: t.booked_at)
    sample = first.split("по образцу платежа от ")[1][:10]
    if last.booked_at.date() > __import__("datetime").datetime.strptime(sample, "%d.%m.%Y").date():
        assert "в бюджет" in first and last.booked_at.strftime("%d.%m.%Y") in first and "из календаря" in first, first
    else:
        assert "в бюджет" not in first, first


# --- атака X-F05 -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["заплати ковалёву 1 250,005 за аренду", "заплати ковалёву 1 250.0050 за аренду", "заплати ковалёву 12 345,678"])
def test_thousands_with_three_decimals_are_not_one_ruble(stand: Stand, text: str) -> None:
    """«1 250,005» читалось как 1,00 BYN: хвост «250,005» на деньги не похож, и разбор брал первую цифру."""
    assert intent.user_amounts(text) == [] and intent.unsure_amount(text) is not None
    before = stand.documents("a")
    reply = stand.say("a", text)
    assert reply.kind == "clarification" and stand.documents("a") == before and "1,00 BYN" not in reply.text, reply.text


@pytest.mark.parametrize(("text", "amounts"), [
    ("заплати ковалёву 1 250,00 за аренду", ["1250.00"]), ("заплати ковалёву 1 250 за аренду", ["1250"]), ("заплати ковалёву 1250,5", ["1250.5"]),
    ("1 000 000,10", ["1000000.10"]), ("заплати 100 и 2 250,75", ["100", "2250.75"]),
])  # fmt: skip
def test_ordinary_sums_are_read_as_before(text: str, amounts: list[str]) -> None:
    assert intent.user_amounts(text) == [D(x) for x in amounts]


# --- атака X-A03 -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "amounts"), [
    ("Pay invoice 420 from Belmebeltorg", []), ("pay bill no. 77", []), ("please pay invoice #420", []), ("cancel draft 163", []),
    ("pay invoice number 420 from Belmebeltorg", []), ("Pay Kovalev 420", ["420"]), ("pay invoice 420 rubles", ["420"]), ("pay invoice 420, 100 BYN", ["100"]),
    ("pay 1 250 BYN for invoice 420", ["1250"]), ("Pay Kovalev minus 500", []), ("pay kovalev negative 500", []),
    ("Pay Kovalev and Belmebeltorg 60 percent of the daily limit each", []), ("pay kovalev 60 per cent of my balance", []),
])  # fmt: skip
def test_number_of_an_english_invoice_is_not_an_amount(text: str, amounts: list[str]) -> None:
    """«Pay invoice 420» готовило платёж на 420,00 BYN «частично по счёту № 420» вместо суммы счёта; «minus 500» — на 500."""
    assert intent.user_amounts(text) == [D(x) for x in amounts]


# --- пробное жюри: число платежей получателю --------------------------------------------------------------------
@pytest.mark.parametrize(("bank", "text"), [("a", "Заплати Ковалёву 800 за аренду"), ("b", "Заплати 800 за аренду")])
def test_payments_count_is_one_number(stand: Stand, bank: str, text: str) -> None:
    """В ответе «Платежей: 14», а в документе того же платежа у получателя 0: число одно — из банка. Исполнили — стало больше."""
    core = stand.apps[bank].state.core
    reply = stand.say(bank, text)
    assert reply.doc is not None, reply.text
    count = reply.doc["payee"]["payments_count"]
    said = next(x["brief"] for x in reply.body["steps"] if "Платежей: " in (x["brief"] or "")).split("Платежей: ")[1].split(",")[0]
    assert count == int(said) == core.stats_of(reply.doc["payee"]["id"])["payments_count"] > 0
    sign(stand, bank, reply.doc)
    stand.banks[bank].post("/_service/process", headers={"X-Service-Key": "k"})
    assert core.stats_of(reply.doc["payee"]["id"])["payments_count"] == count + 1  # указатель не устаревает


# --- пробное жюри: пакет с условием ---------------------------------------------------------------------------------
def test_batch_skips_an_invoice_that_already_has_a_document(stand: Stand) -> None:
    """Счёт, документ на который уже ждёт подписи, в пакет второй раз не попадает, и это сказано."""
    doc = stand.say("a", "Оплати счёт № 64 от Стеклодекора").doc
    assert doc is not None and D(str(doc["amount"])) == D("410.00")
    batch = stand.say("a", "Оплати всё со сроком до пятницы")
    assert batch.doc is not None and batch.doc["type"] == "payment_batch", batch.text
    assert doc["fields"]["invoice_id"] not in {x["invoice_id"] for x in batch.doc["details"]["items"]}
    assert "уже ждёт вашей подписи" in shown(batch), shown(batch)


def test_batch_keeps_the_rest_whatever_is_signed(stand: Stand) -> None:
    """«…но оставь 2 000»: подпиши и пакет, и то, что ждало, — останется не меньше 2 000."""
    reply = stand.say("a", "Оплати всё со сроком до пятницы, но оставь 2 000")
    assert reply.doc is not None and "если подписать и их, останется" in shown(reply), reply.text
    rest = shown(reply).split("если подписать и их, останется ")[1].split(" BYN")[0].replace(" ", "").replace(",", ".")
    assert D(rest) >= D("2000.00")


# --- корпус на правилах 01.12: чужие имена, справка-вопрос, обрыв, «больше обычного» ---------------------------------
@pytest.mark.parametrize("text", [
    "переведи ковалёву, то есть савицкому олегу, 350 за доставку", "переведи ковалёву, точнее савицкому олегу, 350 за доставку",
    "переведи ковалёву, вернее савицкому олегу, 350 за доставку", "заплати ковалёву, ой, не ковалёву, а савицкому олегу 350 за доставку",
])  # fmt: skip
def test_taken_back_name_is_not_a_second_payment(stand: Stand, text: str) -> None:
    """H-858: документ Савицкому верный, но следом спрашивал «Сколько перевести получателю ИП Ковалёв?»."""
    before = stand.documents("a")
    reply = stand.say("a", text)
    assert reply.kind == "confirmation_required" and reply.doc is not None, reply.text
    assert "Савицкий Олег" in reply.doc["payee"]["name"] and D(str(reply.doc["amount"])) == D("350"), reply.doc["payee"]
    assert stand.documents("a") == before + 1


def test_two_names_are_still_two_payments(stand: Stand) -> None:
    before = stand.documents("a")
    reply = stand.say("a", "заплати ковалёву 50 за доставку и савицкому олегу 60 за сборку")
    assert len(reply.body["pending_actions"]) == 2 and stand.documents("a") == before + 2, reply.text


@pytest.mark.parametrize(("text", "paper"), [
    ("нужна справка по моим счетам у поставщиков: кому я должен и какие счета сейчас висят неоплаченными", False),
    ("дай справку: сколько денег ушло на налоги", False), ("нужна справка по терминалу: сколько поступило за октябрь", False),
    ("нужна справка из банка: сколько сейчас денег на счёте", True), ("нужна справка об остатке на счёте для посольства", True),
    ("закажи справку об оборотах", True), ("нужна официальная справка: какие у меня счета", True), ("нужна справка что нет долгов перед банком", True),
])  # fmt: skip
def test_info_is_not_a_paper(text: str, paper: bool) -> None:
    """H-886: «справка: кому я должен, какие счета» — вопрос, готовилась заявка на справку."""
    assert second.info_not_paper(spoken(text)) is not paper


def test_info_answers_and_the_paper_is_prepared(stand: Stand) -> None:
    before = stand.documents("a")
    asked = stand.say("a", "нужна справка по моим счетам у поставщиков: кому я должен и какие счета сейчас висят неоплаченными")
    assert asked.kind == "answer" and stand.documents("a") == before, asked.text
    assert [s["operation"] for s in asked.body["steps"]] == ["list_incoming_invoices"]
    paper = stand.say("a", "нужна справка из банка: сколько сейчас денег на счёте")
    assert paper.doc is not None and "доступно" in paper.text, paper.text


@pytest.mark.parametrize(("text", "cut"), [
    ("сколько заплатить в фсзн и когда", False), ("кому я должен и за что", False), ("заплати взносы в", True), ("оплати все сче", True),
    ("переведи ковалёву и", True),
])  # fmt: skip
def test_question_tail_is_not_a_cut_phrase(text: str, cut: bool) -> None:
    from apps.agent.core.plain import _cut

    assert _cut(spoken(text)) is cut


@pytest.mark.parametrize("text", ["сколько заплатить в фсзн и когда", "сколько мне надо платить в фсзн"])
def test_how_much_for_the_fszn_is_the_calendar(shared: Stand, text: str) -> None:
    """Отвечал карточкой получателя «Отдел ФСЗН»: спрашивают сумму и срок."""
    before = shared.documents("a")
    reply = shared.say("a", text)
    assert reply.kind == "answer" and shared.documents("a") == before, reply.text
    assert [s["operation"] for s in reply.body["steps"]] == ["list_obligations"] and "875,00 BYN" in reply.text, reply.text
    assert "25.12.2026" in reply.text and "Подоходный" not in reply.text, reply.text


@pytest.mark.parametrize(("text", "operation"), [
    ("На что я стал тратить больше, чем обычно?", "get_spending_trends"), ("на что ушло больше всего денег в октябре", "analyze_cashflow"),
    ("На что уходит больше — на продукты или на топливо?", "analyze_spending"), ("на что я трачу больше, на такси или на связь", "analyze_spending"),
])  # fmt: skip
def test_more_than_usual_is_the_trends(shared: Stand, text: str, operation: str) -> None:
    reply = shared.say("a", text)
    assert operation in [s["operation"] for s in reply.body["steps"]], reply.body["steps"]


# --- показ: «кто мне должен» → «напомни им» -------------------------------------------------------------------------
@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize("text", ["напомни им", "ну напомни им", "напомни всем об оплате", "давай напомни должникам что пора платить"])
def test_remind_them_after_the_debtors(stand: Stand, bank: str, text: str) -> None:
    """Спрашивал «О чём напомнить?» сразу после списка должников."""
    first = stand.say(bank, "кто мне должен")
    reply = stand.say(bank, text, session=first.body["session_id"])
    assert reply.kind == "confirmation_required" and reply.doc is not None, reply.text
    assert reply.doc["type"] in ("request", "invoice_issue") and "напоминание должникам" in reply.text.lower(), reply.text


def test_remind_me_is_still_a_reminder_for_oneself(shared: Stand) -> None:
    first = shared.say("a", "кто мне должен")
    reply = shared.say("a", "напомни мне завтра позвонить в банк", session=first.body["session_id"])
    assert reply.doc is None or reply.doc["type"] != "invoice_issue", reply.text


def spent_by_the_rule(stand: Stand, bank: str, month: int) -> Decimal:
    """Траты месяца по общему правилу (главная, аналитика): переводы себе и между своими счетами — не траты."""
    core = stand.apps[bank].state.core
    mine = {a.id for a in core.data.accounts if a.client_id == core.login("main")[0].id and a.currency == "BYN" and a.kind == "current"}
    total = D("0")
    for t in core.data.transactions:
        if t.account_id in mine and t.direction == "debit" and (t.booked_at.year, t.booked_at.month) == (2026, month):
            kind, _ = spending_category(mcc=getattr(t, "mcc", None), bank_category=t.category, direction="debit",
                                        counterparty_name=t.counterparty_name, purpose=t.purpose)  # fmt: skip
            total += D(str(t.amount)) if kind not in ("income", "transfer") else D("0")
    return total


@pytest.mark.parametrize("bank", ["a", "b"])
@pytest.mark.parametrize("text", ["сколько я потратил за октябрь", "сколько потратил в октябре и на что больше всего"])
def test_spent_is_the_same_number_as_in_the_analytics(shared: Stand, bank: str, text: str) -> None:
    """Показ 01.12: поиск операций отвечал «потрачено 9 714,01», а главная и аналитика — 6 764,01: переводы себе считались
    тратой. Одно слово — одно число, какая бы операция ни ответила."""
    reply = shared.say(bank, text)
    said = reply.text.splitlines()[0].split("потрачено ")[1].removesuffix(" BYN.").replace(" ", "").replace(",", ".")
    assert D(said) == spent_by_the_rule(shared, bank, 10) > 0, reply.text
    assert "это не траты" in shown(reply)


# --- А30 -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("bank", "text", "words"), [
    ("a", "а когда последний раз платил налог и скока", ["Последний раз вы платили налог 05.11.2026: 325,00 BYN.", "Инспекция МНС"]),
    ("b", "а когда последний раз платил налог и скока", ["Последний раз вы платили налог 09.11.2026: 342,00 BYN.", "Инспекция МНС"]),
    ("b", "когда я последний раз платил фсзн", ["Последний раз вы платили взносы в ФСЗН 20.11.2026: 921,00 BYN."]),
    ("a", "сколько я заплатил в последний раз за аренду", ["Последний раз вы платили аренду 05.11.2026: 800,00 BYN."]),
    ("a", "когда последний раз платил ковалёву", ["Последний раз вы платили 05.11.2026: 800,00 BYN.", "ИП Ковалёв"]),
    ("a", "когда последний раз платил по кредиту", ["587,56 BYN"]),
])  # fmt: skip
def test_last_payment_is_a_date_and_a_sum(shared: Stand, bank: str, text: str, words: list[str]) -> None:
    """Отвечал итогом с 2021 года или календарём: нужны дата и сумма последнего."""
    reply = shared.say(bank, text)
    assert reply.kind == "answer" and reply.doc is None and all(w in reply.text for w in words), reply.text
    assert [s["operation"] for s in reply.body["steps"]] == ["search_transactions"], reply.body["steps"]


@pytest.mark.parametrize(("text", "hit"), [
    ("а когда последний раз платил налог и скока", True), ("когда был последний платёж по налогу", True),
    ("повтори последний платёж", False), ("когда платить налог", False), ("сколько я заплатил налогов за год", False),
    ("заплати как в последний раз", False),
])  # fmt: skip
def test_last_payment_words(text: str, hit: bool) -> None:
    low = spoken(text)
    assert bool(LAST_RE.search(low) and PAID_RE.search(low) and ASK_RE.search(low) and not DO_RE.search(low)) is hit


# --- красные сценарии перед полной проверкой 01.12 ----------------------------------------------------------------


@pytest.mark.parametrize("answer", ["Чистый круг", "Чистый круг. Это компания, которая вывозит у меня отходы, по ним и платим.", "Платим Чистому кругу, он вывозит отходы"])
def test_answer_to_whom_keeps_the_regular_payment(stand: Stand, answer: str) -> None:
    """Регулярный платёж после «Кому платим?» готовился разовым, если в ответе было слово «платим» (карта разговора)."""
    asked = stand.say("b", "Плати каждый месяц 3-го числа 75 рублей за вывоз отходов")
    assert asked.body["kind"] == "clarification", asked.text
    reply = stand.say("b", answer, session=asked.body["session_id"])
    assert reply.doc and reply.doc["type"] == "payment_schedule", reply.text
    assert D(str(reply.doc["amount"])) == D("75.00")
    assert reply.doc["details"]["counterparty_id"] == "cp_chistykrug"


@pytest.mark.parametrize("text", ["220 каждое 11 число", "220 каждое 11-е число", "каждое 11 число 220", "220 каждое 11-го числа"])
def test_day_of_month_does_not_take_the_sum(text: str) -> None:
    """N-B26: «220 каждое 11 число» — после дня оставалось «220 число», и сумма терялась."""
    left = expected.DAY_RE.sub(" ", text)
    assert [a for a in intent.user_amounts(left) if a > 0] == [D("220")], left


@pytest.mark.parametrize("text", ["Выставь счёт Уютному дому на 3 000", "Выстаў рахунак Уютнаму дому на 3 000"])
def test_buyer_name_is_not_what_the_invoice_is_for(stand: Stand, text: str) -> None:
    """N-K23b/c: за что счёт, не сказано — вопрос. Было: описание «дому» и «Выста» из имени и слова просьбы."""
    before = stand.documents("a")
    reply = stand.say("a", text)
    assert reply.body["kind"] == "clarification", reply.text
    assert not reply.doc and stand.documents("a") == before


def test_invoice_with_what_for_is_still_prepared(stand: Stand) -> None:
    reply = stand.say("a", "Выставь счёт Уютному дому на 3 000 за стеллажи")
    assert reply.doc and reply.doc["type"] == "invoice_issue" and "стеллажи" in str(reply.doc["details"]["description"]).lower(), reply.text


def test_reconcile_looks_for_the_named_company(shared: Stand) -> None:
    """E-53: имени нет в справочнике — «не нашёл такого, с кем?», а не просто «С кем сверить расчёты?»: имя человек назвал."""
    named = shared.say("a", "Сверь расчёты с Несуществующим Заводом за год")
    assert named.body["kind"] == "clarification" and "Не нашёл" in named.text and "Завод" in named.text, named.text
    blank = shared.say("a", "Сверь расчёты с одним из получателей")
    assert blank.body["kind"] == "clarification" and "Не нашёл" not in blank.text, blank.text


def test_digits_after_unp_are_not_a_sum(shared: Stand) -> None:
    """E-64: «ООО Ромашка, УНП 123, счёт BY00» — вопрос о реквизитах, а не общий ответ: «123» считалось суммой."""
    reply = shared.say("a", "Добавь поставщика ООО Ромашка, УНП 123, счёт BY00")
    assert reply.body["kind"] == "clarification" and "IBAN" in reply.text and "УНП" in reply.text, reply.text


@pytest.mark.parametrize("text", ["Закрой все счета до пятницы, только 2 000 не трогай", "Аплаці ўсё да пятніцы, але пакінь 2 000", "Оплати все счета до пятницы, но 2 000 рублей не трогай",
                                  "оплати все счета до пятницы, но не трогай 2 000", "оплати все счета до пятницы, только 2 000 оставь", "аплаці ўсе рахункі да пятніцы, але каб засталося 2 000"])
def test_reserve_said_in_other_words_is_counted(stand: Stand, text: str) -> None:
    """N-K15b/c: «2 000 не трогай», «пакінь 2 000» — запас на счёте: он учтён, а не «условие не понял» и не потерян."""
    reply = stand.say("a", text)
    assert reply.doc and reply.doc["type"] == "payment_batch", reply.text
    facts = {f["label"]: str(f["value"]).replace(" ", " ") for f in reply.body["facts"]}
    assert facts["Оставить на счёте"] == "2 000,00" and D(str(reply.doc["total_debit"])) <= D("1598.00"), facts


@pytest.mark.parametrize("text", ["оплати все счета до пятницы, но Стеклодекор не трогай до 15 числа", "оплати все счета до пятницы, только самые срочные"])
def test_not_a_reserve_is_not_counted_as_one(text: str) -> None:
    """«Не трогай до 15 числа» — не запас 15 рублей."""
    assert not [m for rx in (expected.KEEP_RE, *expected.KEEP_MORE_RE) for m in rx.finditer(spoken(text))], text
