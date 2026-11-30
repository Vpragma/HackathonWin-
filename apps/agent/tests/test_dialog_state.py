"""Диалог как у живого человека (work/HUMAN.md, 29.11.2026): состояние разговора держит код, а не модель.

Что здесь проверяется:
- «руб» — это BYN, «тыщу» — это 1 000, «отправь … 100 руб» — это просьба подготовить платёж: без вопроса;
- ответ на вопрос (вариант или свой текст) — это ответ, а не новый запрос; «напишу сам» ничего не отправляет;
- не больше двух уточнений на запрос и не один и тот же вопрос подряд;
- модель ответила текстом вместо операции — один повтор, потом встроенные правила; «Готово» без документа нет;
- получатель не подменяется похожим: «Отдел ФСЗН Ленинского района» — не инспекция МНС того же района.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from apps.agent.core import intent
from apps.agent.gateway.names import agrees
from apps.agent.llm.base import LLMRequest, LLMResponse, ToolCall
from apps.agent.tests.conftest import Service, make_service

FSZN_LIVE = "отправь Отдел ФСЗН Ленинского района г. Минск 100 руб"


# --- слова о деньгах -----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("said", "understood", "amount"),
    [
        (FSZN_LIVE, "отправь Отдел ФСЗН Ленинского района г. Минск 100 BYN", "100"),
        ("кинь Ковалёву пятихатку за аренду", "кинь Ковалёву 500 за аренду", "500"),
        ("Заплати Ковалёву тыщу за аренду", "Заплати Ковалёву 1000 за аренду", "1000"),
        ("переведи Савицкому две тысячи рублей", "переведи Савицкому 2000 BYN", "2000"),
        ("Заплати Ковалёву 2к за аренду", "Заплати Ковалёву 2000 за аренду", "2000"),
        ("Заплати Ковалёву 2 тыс за аренду", "Заплати Ковалёву 2000 за аренду", "2000"),
        ("скинь Ковалёву полторы тыщи", "скинь Ковалёву 1500", "1500"),
        ("заплати Ковалёву 1 250,50 р. за аренду", "заплати Ковалёву 1 250,50 BYN за аренду", "1250.50"),
    ],
)
def test_money_words_become_byn_amounts(said: str, understood: str, amount: str) -> None:
    text, _ = intent.normalize_money(said)
    assert text == understood
    assert intent.user_amounts(text) == [Decimal(amount)]
    assert "create_payment_draft" in intent.allowed_drafts(text)


@pytest.mark.parametrize(
    "said",
    [
        "Покажи выписку за двадцать дней",
        "Сколько я потратил за три месяца?",
        "Напомни через двадцать дней",
        "Какой остаток?",
    ],
)
def test_number_words_outside_money_talk_stay_words(said: str) -> None:
    text, notes = intent.normalize_money(said)
    assert text == said and notes == []


def test_answer_to_amount_question_is_money_talk() -> None:
    text, notes = intent.normalize_money("тыщу", about_money=True)
    assert text == "1000" and notes == [("тыщу", Decimal(1000))]
    assert intent.normalize_money("тыщу")[0] == "тыщу"  # без вопроса о сумме слово остаётся словом


# --- получатель не подменяется похожим -----------------------------------------------------------------------
def test_name_must_not_contradict_the_words() -> None:
    query = "Отдел ФСЗН Ленинского района г. Минск"
    assert agrees(query, "Отдел ФСЗН Ленинского района г. Минска")
    assert not agrees(query, "Инспекция МНС по Ленинскому району г. Минска")
    assert not agrees("Минск", "Инспекция МНС по Ленинскому району г. Минска")  # общее слово — не совпадение
    assert agrees("Ковалёву", "ИП Ковалёв Сергей Михайлович")
    assert agrees("ООО Белмебельторг", "ООО «Белмебельторг»")


@pytest.fixture
def svc(tmp_path: Path):
    s = make_service(tmp_path)
    with s.client:
        yield s


def plain(text: str) -> str:
    """Суммы в ответах — с неразрывными пробелами; для сравнения в тесте делаем их обычными."""
    return text.replace(chr(0xA0), " ")


def new_docs(svc: Service, before: int) -> list:
    return list(svc.documents().values())[before:]


# --- переписка человека 29.11, шаг за шагом ------------------------------------------------------------------
def test_live_fszn_request_asks_purpose_once_and_prepares_the_payment(svc: Service) -> None:
    before = len(svc.documents())
    q = svc.chat(FSZN_LIVE)
    # валюту и «что сделать» помощник не переспрашивает: получатель и сумма названы, не хватает только назначения
    assert q["kind"] == "clarification", q["summary"]
    assert q["summary"] == "Что написать в назначении платежа?"
    labels = [o["label"] for o in q["options"]]
    assert labels[:2] == ["Взносы в ФСЗН за себя", "Взносы в ФСЗН за работников"]
    assert q["options"][-1]["payload"] == {"action": "other"}
    assert len(svc.documents()) == before
    resp = svc.chat(session_id=q["session_id"], option_id=q["options"][0]["id"])
    assert resp["kind"] == "confirmation_required", resp["summary"]
    assert "Отдел ФСЗН Ленинского района" in resp["summary"] and "100,00 BYN" in plain(resp["summary"])
    (doc,) = new_docs(svc, before)
    assert doc.fields.counterparty_id == "cp_fszn" and doc.amount == Decimal("100.00")
    assert doc.fields.purpose.startswith("Обязательные страховые взносы в ФСЗН")


def test_typed_answer_is_the_answer_not_a_new_request(svc: Service) -> None:
    before = len(svc.documents())
    q = svc.chat(FSZN_LIVE)
    resp = svc.chat("взносы за ноябрь", session_id=q["session_id"])
    assert resp["kind"] == "confirmation_required", resp["summary"]
    (doc,) = new_docs(svc, before)
    assert doc.fields.purpose == "взносы за ноябрь" and doc.fields.counterparty_id == "cp_fszn"


def test_amount_and_purpose_are_asked_in_one_question(svc: Service) -> None:
    before = len(svc.documents())
    q = svc.chat("Заплати Ковалёву")
    assert q["kind"] == "clarification" and q["summary"].startswith("Сколько и за что перевести")
    resp = svc.chat("500 за аренду склада", session_id=q["session_id"])
    assert resp["kind"] == "confirmation_required", resp["summary"]
    (doc,) = new_docs(svc, before)
    assert doc.amount == Decimal("500.00") and doc.fields.purpose == "за аренду склада"


def test_write_myself_keeps_the_question_and_sends_nothing(svc: Service) -> None:
    before = len(svc.documents())
    q = svc.chat("Заплати Ковалёву")
    again = svc.chat(session_id=q["session_id"], option_id="other")
    assert again["kind"] == "clarification" and again["options"] == []
    assert "Сколько и за что перевести" in again["summary"]
    resp = svc.chat("тыщу", session_id=q["session_id"])  # ответ словами — на тот же вопрос
    # сумма для Ковалёва непривычная: назначение прошлых платежей молча не берём — спрашиваем, прежнее первым вариантом (Н16)
    assert resp["kind"] == "clarification" and "назначени" in resp["summary"], resp["summary"]
    assert "как в прошлый раз" in resp["options"][0]["label"] and len(svc.documents()) == before
    done = svc.chat(session_id=q["session_id"], option_id=resp["options"][0]["id"])
    assert done["kind"] == "confirmation_required", done["summary"]
    (doc,) = new_docs(svc, before)
    assert doc.amount == Decimal("1000.00")


def test_changed_mind_in_the_middle_of_a_question(svc: Service) -> None:
    before = len(svc.documents())
    q = svc.chat("Заплати Белмебельторгу 300")
    resp = svc.chat("не надо", session_id=q["session_id"])
    assert resp["kind"] == "answer" and "ничего не делаю" in resp["summary"]
    assert len(svc.documents()) == before
    # вопрос снят: следующая реплика — уже новый запрос
    balance = svc.chat("сколько денег на счёте", session_id=q["session_id"])
    assert balance["kind"] == "answer" and "BYN" in balance["summary"]


def test_other_question_in_the_middle_is_a_new_request(svc: Service) -> None:
    q = svc.chat("Заплати Белмебельторгу 300")
    resp = svc.chat("а какой у меня остаток?", session_id=q["session_id"])
    assert resp["kind"] == "answer" and "доступно" in resp["summary"]


def test_option_typed_by_hand_is_the_same_as_a_click(svc: Service) -> None:
    before = len(svc.documents())
    q = svc.chat(FSZN_LIVE)
    resp = svc.chat("Взносы в ФСЗН за работников", session_id=q["session_id"])
    assert resp["kind"] == "confirmation_required", resp["summary"]
    (doc,) = new_docs(svc, before)
    assert doc.fields.purpose == "Обязательные страховые взносы в ФСЗН за работников"


# --- модель, которая ведёт себя как в переписке 29.11 ---------------------------------------------------------
class Scripted:
    """Модель по сценарию: на каждое обращение — следующий ответ из списка (последний повторяется)."""

    name = "test-scripted"

    def __init__(self, *replies) -> None:
        self.replies = list(replies)
        self.requests: list[LLMRequest] = []

    async def complete(self, req: LLMRequest) -> LLMResponse:
        self.requests.append(req)
        reply = self.replies[min(len(self.requests), len(self.replies)) - 1]
        if callable(reply):
            reply = reply(req)
        if isinstance(reply, str):
            return LLMResponse(text=reply, model=self.name)
        return LLMResponse(tool_calls=reply, stop_reason="tool_use", model=self.name)

    async def health(self):
        return "рабочий"


def ask(n: int, question: str, *options: str) -> list[ToolCall]:
    args = {"question": question, "reason": "Нужно уточнить.", "options": list(options)}
    return [ToolCall(id=f"q{n}", name="ask_clarification", arguments=args)]


def test_model_asking_forever_is_stopped_after_two_questions(tmp_path: Path) -> None:
    """Семь уточнений подряд из переписки: третий вопрос человек не увидит — честная остановка."""
    model = Scripted(
        ask(1, "Это тот получатель и сумма?", "Да, подготовить платёж", "Сумма другая — назову"),
        ask(2, "Что сделать с платежом?", "Подготовить", "Отменить"),
        ask(3, "Что вы хотите сделать?", "Создать платёж", "Ничего не отправлять"),
    )
    s = make_service(tmp_path, provider=model)
    with s.client:
        first = s.chat("Что с платежом в ФСЗН?")
        assert first["kind"] == "clarification"
        # «назову» — вариант «напишу сам»: код ничего не отправляет в модель, вопрос остаётся
        assert first["options"][1]["payload"] == {"action": "write"}
        second = s.chat(session_id=first["session_id"], option_id="o1")
        assert second["kind"] == "clarification" and second["summary"] != first["summary"]
        third = s.chat(session_id=first["session_id"], option_id="o1")
        assert third["kind"] == "answer", third
        assert "останавливаюсь" in third["summary"] and "Документов по этому запросу не создано" in third["summary"]
        assert [o["payload"] for o in third["options"]] == [{"action": "restart"}, {"action": "operator"}]
        assert "CLARIFICATION_LIMIT" in s.journal_text()
        # ответ человека дошёл до модели словами — вместе с вопросом, на который он отвечал
        said = model.requests[1].messages[-1].content or ""
        assert "Это тот получатель и сумма?" in said and "Да, подготовить платёж" in said


def test_same_question_twice_is_not_repeated_verbatim(tmp_path: Path) -> None:
    model = Scripted(ask(1, "Что именно показать?", "Остатки", "Выписку"))
    s = make_service(tmp_path, provider=model)
    with s.client:
        first = s.chat("Покажи что-нибудь")
        second = s.chat("не знаю даже", session_id=first["session_id"])
        assert second["kind"] == "clarification"
        assert second["summary"] != first["summary"] and second["summary"].startswith("Не понял ответ.")


def test_text_instead_of_operation_gets_one_retry_then_rules(tmp_path: Path) -> None:
    """«Готово» без единой операции: код возвращает ответ модели на исправление, потом отвечает правилами."""
    model = Scripted("Готово! Платёж на 100 BYN подготовлен.", "Платёж на 100 BYN готов, осталось подписать.")
    s = make_service(tmp_path, provider=model)
    with s.client:
        before = len(s.documents())
        resp = s.chat(FSZN_LIVE)
        # модель дважды «сделала» платёж словами — ход довели встроенные правила: получатель найден, вопрос задан
        assert resp["kind"] == "clarification" and resp["summary"] == "Что написать в назначении платежа?"
        assert len(s.documents()) == before
        journal = s.journal_text()
        assert "MODEL_RETRY" in journal and "MODEL_FAILED" in journal
        assert len(model.requests) == 2
        assert "Проверка кода: ответ не принят" in (model.requests[1].messages[-1].content or "")


def test_ready_is_never_said_without_a_document(tmp_path: Path) -> None:
    """Модель на вопрос ответила выдумкой с числом — человек не увидит ни её, ни «Готово»."""
    model = Scripted("На счёте 9 999 999,99 BYN.", "На счёте 9 999 999,99 BYN.")
    s = make_service(tmp_path, provider=model)
    with s.client:
        resp = s.chat("Расскажи что-нибудь про мои деньги")
        assert resp["kind"] in ("answer", "clarification")
        assert not re.search(r"(?<![а-яё])готово(?![а-яё])", resp["summary"].lower()), resp["summary"]
        assert "9 999 999,99" not in resp["summary"]
        assert not resp["pending_actions"]


# «Готово» звучит так, будто дело сделано, — его нет ни в одном шаблоне: документ подготовлен, подписывает
# человек («Подготовил … Осталось подписать»; переписка человека 16:00, замечание 5)
READY_KEYS: set[str] = set()


def test_word_ready_lives_only_in_document_templates() -> None:
    """«Готово» не появляется ни в одном шаблоне ответа помощника (переписка 16:00, замечание 5)."""
    data = json.loads((Path(__file__).resolve().parents[3] / "texts" / "agent.ru.json").read_text(encoding="utf-8"))

    def walk(node, path=""):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from walk(value, f"{path}.{key}" if path else key)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                yield from walk(value, f"{path}[{i}]")
        elif isinstance(node, str):
            yield path, node

    found = {path for path, text in walk(data) if re.search(r"(?<![а-яё])готово(?![а-яё])", text.lower())}
    assert found == READY_KEYS, found ^ READY_KEYS


def pay(n: int, **args) -> list[ToolCall]:
    return [ToolCall(id=f"p{n}", name="create_payment_draft", arguments={"counterparty_id": "cp_kovalev", **args})]


def test_purpose_is_taken_from_human_words_not_from_model_paraphrase(tmp_path: Path) -> None:
    """Живой прогон 29.11: на «за свет» модель написала «электроэнергия» — в документ идут слова человека."""
    model = Scripted(pay(1, amount="150", purpose="Оплата электроэнергии по договору"), "Платёж подготовлен.")
    s = make_service(tmp_path, provider=model)
    with s.client:
        before = len(s.documents())
        resp = s.chat("переведи Ковалёву 150 р. за свет")
        assert resp["kind"] == "confirmation_required", resp["summary"]
        (doc,) = new_docs(s, before)
        assert doc.fields.purpose == "Оплата за свет" and doc.amount == Decimal("150.00")


def test_invented_purpose_is_not_accepted_code_asks_once(tmp_path: Path) -> None:
    """Человек не сказал, за что платёж: назначение модели («Взносы…») — выдумка, код спрашивает сам."""
    model = Scripted(pay(1, amount="300", purpose="Оплата услуг по договору"), "Платёж подготовлен.")
    s = make_service(tmp_path, provider=model)
    with s.client:
        before = len(s.documents())
        resp = s.chat("Заплати Ковалёву 300")
        # назначение модели — выдумка, документа с ним нет; сумма для Ковалёва непривычная — назначение прошлых платежей
        # молча не берётся, код спрашивает (круг 3, Н16), прежнее — первым вариантом
        assert resp["kind"] == "clarification" and "назначени" in resp["summary"], resp["summary"]
        assert len(s.documents()) == before and "как в прошлый раз" in resp["options"][0]["label"]
        assert "PURPOSE_NOT_FROM_USER" in s.journal_text()
        done = s.chat("за ремонт двери", session_id=resp["session_id"])
        assert done["kind"] == "confirmation_required", done["summary"]
        (doc,) = new_docs(s, before)
        assert "ремонт двери" in doc.fields.purpose and "услуг по договору" not in doc.fields.purpose


def test_needless_model_question_is_not_shown_rules_prepare_the_payment(tmp_path: Path) -> None:
    """Живой прогон 29.11: получатель и сумма названы, а модель спрашивает, не вызвав ни одной операции.
    Человек такого вопроса не видит: один повтор, потом ход доводят встроенные правила."""
    question = ask(1, "Подготовить платёж на 1000 BYN или только проверить реквизиты?", "Подготовить", "Проверить")
    model = Scripted(question, question)
    s = make_service(tmp_path, provider=model)
    with s.client:
        before = len(s.documents())
        resp = s.chat("Заплати Ковалёву тыщу за аренду")
        assert resp["kind"] == "confirmation_required", resp["summary"]
        assert "только проверить" not in resp["summary"]
        (doc,) = new_docs(s, before)
        assert doc.amount == Decimal("1000.00") and doc.fields.counterparty_id == "cp_kovalev"
        journal = s.journal_text()
        assert "MODEL_RETRY" in journal and "MODEL_FAILED" in journal


def test_model_obeys_after_one_rejected_question(tmp_path: Path) -> None:
    """После отклонённого вопроса модель делает дело сама — правила не понадобились."""
    model = Scripted(
        ask(1, "Это тот получатель и сумма?", "Да", "Нет"),
        pay(2, amount="300", purpose="Оплата за аренду"),
        "Платёж подготовлен, осталось подписать.",
    )
    s = make_service(tmp_path, provider=model)
    with s.client:
        before = len(s.documents())
        resp = s.chat("Заплати Ковалёву 300 за аренду")
        assert resp["kind"] == "confirmation_required", resp["summary"]
        assert len(new_docs(s, before)) == 1
        journal = s.journal_text()
        assert "MODEL_RETRY" in journal and "MODEL_FAILED" not in journal


def test_amounts_in_model_question_are_shown_in_house_format(tmp_path: Path) -> None:
    model = Scripted(ask(1, "Показать операции больше 1000 BYN или все?", "Больше 1000 BYN", "Все"))
    s = make_service(tmp_path, provider=model)
    with s.client:
        resp = s.chat("Покажи что-нибудь интересное")
        assert resp["kind"] == "clarification"
        assert "1 000,00 BYN" in plain(resp["summary"]) and "1000 BYN" not in resp["summary"]
        assert "1 000,00 BYN" in plain(resp["options"][0]["label"])


def test_period_question_without_named_period_is_not_shown(tmp_path: Path) -> None:
    """Класс К14: человек период не называл, а модель спрашивает «за какой период?» — вопрос не показывается,
    берутся последние 30 дней с пометкой «Предположил» (docs/13, раздел 3, правило 4)."""
    model = Scripted(
        ask(1, "За какой период показать операции?", "Этот месяц", "Прошлый месяц"),
        [ToolCall(id="s1", name="search_transactions", arguments={})],
        "Последние операции — в таблице ниже.",
    )
    s = make_service(tmp_path, provider=model)
    with s.client:
        resp = s.chat("глянь, что там было по операциям")
        assert resp["kind"] == "answer", resp["summary"]
        assert any("Период не назван" in a["text"] for a in resp["assumptions"])
        journal = s.journal_text()
        assert "MODEL_RETRY" in journal and "период не назван" in journal
