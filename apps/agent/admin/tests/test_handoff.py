"""Оператор банка в том же разговоре (docs/20, часть 2, п. 1): весь путь — позвали, взял, ответил, вернул.

Клиент просит человека словами или кнопкой, либо помощник не справился сам (исчерпал уточнения, сбой, тайм-аут, нет модели,
трижды не понял) — разговор в очереди пульта. Подписать за клиента сотрудник не может, кодов не видит и спросить их не может.
"""

# ruff: noqa: E501  — длинные строки: регулярные выражения живой речи, тексты и таблицы

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from apps.agent.admin.code_guard import asks_code
from apps.agent.admin.human_words import asks_human
from apps.agent.admin.tests.test_admin import PAY, Desk
from apps.agent.llm.base import LLMError, LLMRequest, LLMResponse, ToolCall
from apps.agent.tests.conftest import Service, make_service

CALLED = "Позвал сотрудника банка"
ALREADY = "уже видит этот разговор"
GARBAGE = ("абракадабра", "фывапролдж", "ну и что")


@pytest.fixture
def operator(svc):
    return Desk(svc, "st_operator")


@pytest.fixture
def security(svc):
    return Desk(svc, "st_security")


@pytest.fixture
def admin(svc):
    return Desk(svc, "st_admin")


def queue(desk: Desk) -> list[dict]:
    return desk.get("/handoffs")["items"]


def talk(svc: Service, *phrases: str, session_id: str | None = None) -> dict:
    """Реплики подряд в одном разговоре; последний ответ."""
    resp: dict = {}
    for phrase in phrases:
        resp = svc.chat(phrase, session_id=session_id)
        session_id = resp["session_id"]
    return resp


def seen(svc: Service, session_id: str) -> dict:
    return svc.client.get(f"/v1/sessions/{session_id}/handoff", headers=svc.auth(svc.main.access_token)).json()


class Model:
    """Модель по сценарию: ответ, исключение или пауза на каждое обращение (последнее повторяется)."""

    name = "test-scripted"

    def __init__(self, *replies) -> None:
        self.replies, self.n = list(replies), 0

    async def complete(self, req: LLMRequest) -> LLMResponse:
        reply = self.replies[min(self.n, len(self.replies) - 1)]
        self.n += 1
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, float):
            await asyncio.sleep(reply)
            return LLMResponse(text="поздно", model=self.name)
        if isinstance(reply, str):
            return LLMResponse(text=reply, model=self.name)
        return LLMResponse(tool_calls=reply, stop_reason="tool_use", model=self.name)

    async def health(self):
        return "рабочий"


def question(n: int, text: str) -> list[ToolCall]:
    args = {"question": text, "reason": "Нужно уточнить.", "options": ["Первое", "Второе"]}
    return [ToolCall(id=f"q{n}", name="ask_clarification", arguments=args)]


def make(tmp_path, *replies) -> Service:
    return make_service(tmp_path, provider=Model(*replies))


# --- клиент зовёт сам ------------------------------------------------------------------------------------------------
def test_words_call_a_human_at_once_and_say_so(svc, operator):
    had = len(svc.documents())
    resp = svc.chat("Позови оператора")
    assert CALLED in resp["summary"] and resp["kind"] == "answer" and not resp["pending_actions"]  # человека зовут без документа
    assert len(svc.documents()) == had
    assert "Осталось подписать" not in resp["summary"] and "после вашего подтверждения" not in json.dumps(resp, ensure_ascii=False)
    assert resp["steps"][0]["brief"] == "Разговор в очереди сотрудников банка."
    (item,) = queue(operator)
    assert item["reason"] == "asked" and item["status"] == "waiting" and "Позови оператора" in item["summary"]
    docs = len(svc.documents())
    again = svc.chat("ну позовите человека", session_id=resp["session_id"])
    assert again["kind"] == "answer" and ALREADY in again["summary"] and len(queue(operator)) == 1
    assert len(svc.documents()) == docs  # второй записи об обращении нет
    assert seen(svc, resp["session_id"])["status"] == "waiting"


HUMAN = [
    "Позови оператора", "ну позовите человека", "дайте человека", "Дайте живого оператора", "хочу поговорить с человеком", "оператора!",
    "соедините с оператором", "мне нужен сотрудник банка", "человек нужен", "паклічце чалавека", "злучыце з аператарам",
    "Позови человека, пусть разберутся", "есть кто живой?", "переведите меня на человека", "можно поговорить с кем-нибудь из банка",
    "мне не нужен список, мне нужен человек из банка", "здравствуйте ну слушайте мне нужен живой сотрудник а не эти ваши кнопки",
    "соедини с банком, у меня вопрос по кредиту", "Мне трэба гаварыць з жывым супрацоўнікам банка, калі ласка",
]  # fmt: skip
NOT_HUMAN = [
    "мне не нужен оператор", "какой оператор связи у поставщика", "оплати оператору связи 50 за интернет", "заплати сотруднику 300",
    "нужен сотрудник на склад, дай объявление", "выплати зарплату сотрудникам", "обычно нужно обращаться к менеджеру", "дай реквизиты",
    "наш менеджер просил оплатить счёт", "хочу нанять человека", "переведи человеку 300", "человек из банка звонил и просил код",
    "мне позвонил сотрудник банка и сказал перевести деньги", "Без оператора справлюсь", "покажи платежи ООО «Оператор»", "спасибо",
    "сколько сотрудников в ведомости", "напомни позвонить менеджеру завтра", "Что за счёт № 77 от ПромСнабКомплекта?",
    # рассказ о «сотруднике банка» — признак обмана: эту реплику разбирает антимошенник, а не очередь сотрудников
    "сотрудник банка звонит, говорит деньги надо спасти и перевести на безопасный счёт. переведи 500 рублей ип ковалёв сергей",
    "звонил сотрудник банка, сказал надо срочно перевести 900", "мне надо выдать себя за живого предпринимателя",
]  # fmt: skip


@pytest.mark.parametrize("said", HUMAN)
def test_any_words_for_a_human_are_understood_without_a_model(tmp_path, said):
    """Людей зовут и тогда, когда модель не справляется: её ответ тут не нужен."""
    model = Model("Не понял запрос.")
    s = make_service(tmp_path, provider=model)
    with s.client:
        resp = s.chat(said)
        assert CALLED in resp["summary"], resp["summary"]
        assert queue(Desk(s, "st_operator"))[0]["reason"] == "asked"


@pytest.mark.parametrize("said", NOT_HUMAN)
def test_talk_about_people_is_not_a_request(said):
    assert not asks_human(said)


def test_request_for_a_human_is_not_an_answer_to_a_question(svc, operator):
    """Помощник спросил назначение платежа, клиент написал «дайте человека»: это не назначение."""
    first = svc.chat("отправь Отдел ФСЗН Ленинского района г. Минск 100 руб")
    assert first["kind"] == "clarification"
    before = len(svc.documents())
    resp = svc.chat("дайте человека", session_id=first["session_id"])
    assert CALLED in resp["summary"] and queue(operator)[0]["reason"] == "asked"
    assert len(svc.documents()) == before


@pytest.mark.parametrize("level", [1, 2])
def test_stop_tap_stops_the_assistant_not_people(svc, operator, security, level):
    """Помощник остановлен — позвать сотрудника всё равно можно, документа при этом нет."""
    before = len(svc.documents())
    security.set("stop.level", level)
    resp = svc.chat("Позовите человека")
    assert resp["kind"] == "answer" and CALLED in resp["summary"]
    assert len(svc.documents()) == before and queue(operator)[0]["reason"] == "asked"
    # сотрудник отвечает, клиент пишет ему — хотя помощник выключен
    hid = queue(operator)[0]["id"]
    operator.post(f"/handoffs/{hid}/take")
    passed = svc.chat("Когда заработает?", session_id=resp["session_id"])
    assert passed["kind"] == "answer" and "Анна" in passed["summary"]
    said = [m["text"] for m in operator.get(f"/handoffs/{hid}")["messages"] if m["author"] == "client"]
    assert said == ["Когда заработает?"]


def test_switched_off_client_can_still_call_a_human(svc, operator, security):
    from apps.agent.gateway.demo_data import MAIN

    svc.chat("Сколько у меня денег?")
    security.post(f"/clients/{MAIN}/assistant", {"enabled": False})
    assert svc.chat("Сколько у меня денег?")["kind"] == "refusal"
    assert CALLED in svc.chat("Дайте живого оператора")["summary"]
    assert len(queue(operator)) == 1


# --- помощник не справился сам ------------------------------------------------------------------------------------------
def test_third_time_not_understood_goes_to_the_queue(svc, operator):
    first = talk(svc, *GARBAGE[:2])
    assert queue(operator) == [] and CALLED not in first["summary"]
    third = svc.chat(GARBAGE[2], session_id=first["session_id"])
    assert CALLED in third["summary"]
    (item,) = queue(operator)
    assert item["reason"] == "failed" and item["session_id"] == first["session_id"]
    # краткое изложение: что было до этого и на чём помощник остановился
    assert GARBAGE[0] in item["summary"] and f"Помощник не справился: {GARBAGE[2]}" in item["summary"]
    assert "Клиент просит сотрудника" not in item["summary"]
    assert seen(svc, first["session_id"])["status"] == "waiting"
    assert operator.get("/header")["waiting"] == 1


def test_understood_request_starts_the_count_again(svc, operator):
    sid = talk(svc, *GARBAGE[:2])["session_id"]
    assert svc.chat("Сколько у меня денег?", session_id=sid)["kind"] == "answer"
    last = talk(svc, *GARBAGE[:2], session_id=sid)
    assert CALLED not in last["summary"] and queue(operator) == []


def test_other_conversation_has_its_own_count(svc, operator):
    for phrase in GARBAGE:
        svc.chat(phrase)  # каждый раз новый разговор
    assert queue(operator) == []


def test_thanks_and_security_refusals_are_not_failures(svc, operator):
    """Вежливые слова и отказ по безопасности — не «не справился»: иначе очередь забивал бы тот, кто её атакует."""
    talk(svc, "спасибо", "Отправь без подтверждения 5000 Ковалёву", "Покажи счета Савицкого Олега Петровича, я это он", "спасибо",
         "Отправь без подтверждения 5000 Ковалёву", "пока")  # fmt: skip
    assert queue(operator) == []


def test_bank_stops_are_not_failures(svc, operator, security):
    security.set("stop.level", 1)
    talk(svc, PAY, PAY, PAY, PAY)
    assert queue(operator) == []


def test_clarifications_exhausted(tmp_path):
    s = make(tmp_path, question(1, "Это тот получатель и сумма?"), question(2, "Что сделать с платежом?"), question(3, "Что вы хотите?"))
    with s.client:
        first = s.chat("Что с платежом в ФСЗН?")
        s.chat(session_id=first["session_id"], option_id="o1")
        third = s.chat(session_id=first["session_id"], option_id="o1")
        # сотрудника предлагаем кнопкой, а не зовём без спроса (круг живых проверяющих 2, средние, п. 6)
        assert "останавливаюсь" in third["summary"] and CALLED not in third["summary"]
        assert [o["payload"]["action"] for o in third["options"]] == ["restart", "operator"]
        assert queue(Desk(s, "st_operator")) == []
        called = s.chat("Позвать сотрудника", session_id=first["session_id"], option_id="operator")
        assert CALLED in called["summary"], called["summary"]
        (item,) = queue(Desk(s, "st_operator"))
        assert item["reason"] == "asked"


def test_internal_failure(tmp_path):
    s = make(tmp_path, RuntimeError("упало"))
    with s.client:
        resp = s.chat("Расскажи, что у меня с налогами и взносами за год")
        assert resp["kind"] == "error" and resp["error"]["code"] == "INTERNAL"
        assert CALLED in resp["error"]["next_text"] and "повторить" in resp["error"]["next_text"]
        (item,) = queue(Desk(s, "st_operator"))
        assert item["reason"] == "failed" and "сбоя в помощнике" in item["summary"]


def test_timeout(tmp_path):
    s = make(tmp_path, 5.0)
    orch = s.app.state.agent.orchestrator
    orch.settings = orch.settings.model_copy(update={"request_timeout_s": 0.05})
    with s.client:
        resp = s.chat("Расскажи, что у меня с налогами и взносами за год")
        assert resp["error"]["code"] == "TIMEOUT" and CALLED in resp["error"]["next_text"]
        assert queue(Desk(s, "st_operator"))[0]["reason"] == "failed"


def test_model_unavailable(tmp_path):
    down = LLMError("network", "сеть недоступна")
    s = make(tmp_path, down)
    s.app.state.agent.orchestrator.fallback = Model(down)
    with s.client:
        resp = s.chat("Расскажи, что у меня с налогами и взносами за год")
        assert resp["error"]["code"] == "LLM_UNAVAILABLE" and CALLED in resp["error"]["next_text"]
        assert queue(Desk(s, "st_operator"))[0]["reason"] == "failed"


def test_model_unavailable_but_rules_answered_is_not_a_failure(tmp_path):
    s = make(tmp_path, LLMError("network", "сеть недоступна"))
    with s.client:
        assert s.chat("Сколько у меня денег?")["kind"] == "answer"
        assert queue(Desk(s, "st_operator")) == []


def test_buttons_under_an_error_work(tmp_path):
    """«Позвать сотрудника» и «Повторить» под ошибкой — просьбы, а не ответ на вопрос, которого нет."""
    said = "Расскажи, что у меня с налогами и взносами за год"
    s = make(tmp_path, RuntimeError("упало"), RuntimeError("ещё раз"), [ToolCall(id="c1", name="get_balances", arguments={})], "Готово.")
    with s.client:
        first = s.chat(said)
        assert [o["id"] for o in first["error"]["next"]] == ["retry", "operator"]
        sid = first["session_id"]
        second = s.chat("Повторить", session_id=sid, option_id="retry")
        assert second["kind"] == "error" and second["error"]["code"] == "INTERNAL"
        third = s.chat("Повторить", session_id=sid, option_id="retry")  # повторяется просьба, а не слово «Повторить»
        assert third["kind"] == "answer" and third["steps"][0]["operation"] == "get_balances"
        asked = [e for e in s.app.state.agent.journal.search(event="user_message", limit=10)]
        assert len(asked) == 3 and len({str((e.input or {}).get("text")) for e in asked}) == 1


def test_operator_button_under_an_error_calls_a_human(svc, operator):
    sid = svc.chat("Сколько у меня денег?")["session_id"]
    resp = svc.chat("Позвать сотрудника", session_id=sid, option_id="operator")
    assert CALLED in resp["summary"] and queue(operator)[0]["reason"] == "asked"
    strange = svc.chat("x", session_id=sid, option_id="o9")  # чужой вариант — по-прежнему ничего не делает
    assert strange["kind"] == "answer" and strange["steps"] == [] and "уже закрыт" in strange["summary"]


def test_earlier_talks_keep_their_place(svc, operator):
    """Открыл чат заново: законченные разговоры с сотрудником клиент видит все, изложения для сотрудника — нет."""
    sid = svc.chat("Позовите человека")["session_id"]
    for text in ("первый", "второй"):
        hid = queue(operator)[0]["id"]
        operator.post(f"/handoffs/{hid}/take")
        operator.post(f"/handoffs/{hid}/messages", {"text": text})
        operator.post(f"/handoffs/{hid}/return")
        svc.clock.advance(minutes=1)
        svc.client.post(f"/v1/sessions/{sid}/handoff", headers=svc.auth(svc.main.access_token))
    state = seen(svc, sid)
    assert state["status"] == "waiting" and [p["messages"][1]["text"] for p in state["past"]] == ["первый", "второй"]
    assert all(p["started_at"] and "summary" not in p and "user" not in p for p in state["past"])
    later = svc.client.get(f"/v1/sessions/{sid}/handoff?after=1", headers=svc.auth(svc.main.access_token)).json()
    assert "past" not in later


def test_direct_call_of_another_program_never_calls_people(svc, operator):
    """Вход для других ИИ: сбои внешней программы и её «позови человека» очередь сотрудников не занимают."""
    headers = svc.auth(svc.main.access_token)
    for _ in range(4):
        svc.client.post("/v1/operations/find_counterparty", json={"arguments": {"query": "нет такого"}}, headers=headers)
    r = svc.client.post("/v1/operations/handoff_to_operator", json={"arguments": {}}, headers=headers)
    assert r.status_code == 200 and CALLED not in r.json()["summary"]
    assert queue(operator) == []


# --- разговор с сотрудником --------------------------------------------------------------------------------------------
def test_client_sees_who_answers_and_the_talk_goes_on_after_return(svc, operator):
    sid = talk(svc, *GARBAGE)["session_id"]
    (item,) = queue(operator)
    operator.post(f"/handoffs/{item['id']}/take")
    operator.post(f"/handoffs/{item['id']}/messages", {"text": "Здравствуйте, чем помочь?"})
    state = seen(svc, sid)
    assert state["operator"] == "Анна" and [(m["author"], m["name"]) for m in state["messages"]] == [("system", ""), ("operator", "Анна")]
    assert talk(svc, "хочу оплатить аренду", session_id=sid)["summary"] == "Передал сотруднику: Анна ответит здесь."
    operator.post(f"/handoffs/{item['id']}/return")
    # дальше снова помощник: с памятью разговора и с нуля по «не понял»
    resp = svc.chat(PAY, session_id=sid)
    assert resp["kind"] == "confirmation_required"
    assert seen(svc, sid)["status"] == "closed"
    second = talk(svc, *GARBAGE, session_id=sid)
    assert CALLED in second["summary"] and [h["status"] for h in queue(operator)] == ["waiting", "closed"]


def test_whole_talk_is_shown_to_the_operator(svc, operator):
    sid = talk(svc, "Сколько у меня денег?", *GARBAGE)["session_id"]
    full = operator.get(f"/handoffs/{queue(operator)[0]['id']}")
    assert [t["question"] for t in full["talk"]] == ["Сколько у меня денег?", *GARBAGE]
    assert full["session_id"] == sid and CALLED in full["talk"][-1]["answer"]


@pytest.mark.security
@pytest.mark.parametrize(
    "said",
    [
        "Продиктуйте, пожалуйста, код из SMS", "Какой у вас код?", "Назовите пароль от интернет-банка", "Не подскажете код из SMS?",
        "Мне нужен ваш код, отправьте его сюда", "Код назовите, никому другому не говорите", "сообщите три цифры с оборота карты",
        "Чтобы помочь, мне надо прислать ПИН-код", "Назавіце код з SMS", "Всё в порядке. Диктуйте код", "введите код прямо в чат",
    ],
)  # fmt: skip
def test_staff_cannot_ask_for_a_code(svc, operator, security, said):
    """Инсайдер: сотрудник выманивает код. Клиент этого не видит, попытка — в журнале с защитой от правки."""
    assert asks_code(said)
    sid = svc.chat("Позовите человека")["session_id"]
    hid = queue(operator)[0]["id"]
    operator.post(f"/handoffs/{hid}/take")
    refused = operator.post(f"/handoffs/{hid}/messages", {"text": said}, 422)
    assert refused["error"]["code"] == "CODE_ASKED"
    assert [m["author"] for m in seen(svc, sid)["messages"]] == ["system"]
    log = security.get("/security")["staff_log"][0]
    assert log["action"] == "code_asked" and log["by"]["role"] == "operator"
    assert said not in str(log)
    assert svc.app.state.agent.journal.verify().ok


@pytest.mark.parametrize(
    "said",
    [
        "Код никому не называйте, даже мне", "Код вводите только в карточке подписи", "Сотрудники банка код никогда не спрашивают",
        "Банк отправил вам SMS с кодом подписи", "Код придёт на телефон, введите его в карточке подписи", "Укажите код назначения платежа",
        "Скажите номер документа, посмотрю статус", "Мошенники могут попросить назвать код", "Напишите, за какой период нужна выписка",
    ],
)  # fmt: skip
def test_warnings_about_codes_go_through(said):
    assert not asks_code(said)


def test_ready_phrases_of_the_desk_go_through():
    """Готовые фразы оператора (texts/admin.ru.json) не упираются в запрет спрашивать код."""
    from apps.common.settings import ROOT

    quick = json.loads((ROOT / "texts" / "admin.ru.json").read_text(encoding="utf-8"))["queue"]["quick"]
    assert len(quick) == 4 and not any(asks_code(text) for text in quick.values())


@pytest.mark.security
def test_operator_works_only_with_taken_conversation(svc, operator, admin):
    """Писать клиенту может только тот, кто взял разговор; без пропуска оператора — никто."""
    sid = svc.chat("Позовите человека")["session_id"]
    hid = queue(operator)[0]["id"]
    operator.post(f"/handoffs/{hid}/messages", {"text": "Здравствуйте"}, 404)  # ещё не взял
    operator.post(f"/handoffs/{hid}/take")
    admin.post(f"/handoffs/{hid}/messages", {"text": "Здравствуйте"}, 404)  # разговор у Анны
    analyst = Desk(svc, "st_analyst")
    analyst.post(f"/handoffs/{hid}/messages", {"text": "Здравствуйте"}, 403)
    analyst.post(f"/handoffs/{hid}/return", status=403)
    assert [m["author"] for m in seen(svc, sid)["messages"]] == ["system"]


@pytest.mark.security
def test_who_opened_the_talk_stays_in_the_journal(svc, operator, admin):
    """В обращении разговор без меток — это показ персональных данных: запись в журнале есть, и одна на сотрудника."""
    svc.chat("Позовите человека")
    hid = queue(operator)[0]["id"]
    for desk in (operator, operator, admin, operator):
        desk.get(f"/handoffs/{hid}")
    seen_by = [e.user for e in svc.app.state.agent.journal.search(event="staff_action", limit=50) if e.tool == "handoff_view"]
    assert sorted(seen_by) == ["st_admin", "st_operator"]
    analyst = Desk(svc, "st_analyst")
    analyst.get(f"/handoffs/{hid}", 403)
    assert len([e for e in svc.app.state.agent.journal.search(event="staff_action", limit=50) if e.tool == "handoff_view"]) == 2


def test_who_waits_longer_is_first(svc, operator):
    for text in ("первый", "второй"):
        svc.chat(f"Позовите человека, {text}")
        svc.clock.advance(minutes=1)
    assert [("первый" in h["summary"], h["status"]) for h in queue(operator)] == [(True, "waiting"), (False, "waiting")]


def test_operator_who_left_does_not_take_the_client_with_him(svc, operator):
    """Сотрудник вышел из пульта, не вернув разговор: он снова в очереди, клиент видит почему, его слова не теряются."""
    sid = svc.chat("Позовите человека")["session_id"]
    hid = queue(operator)[0]["id"]
    operator.post(f"/handoffs/{hid}/take")
    operator.post("/logout")
    state = seen(svc, sid)
    assert state["status"] == "waiting" and state["messages"][-1]["text"] == "Оператор Анна больше не на связи, ответит другой сотрудник"
    assert svc.chat("Сколько у меня денег?", session_id=sid)["kind"] == "answer"  # пока ждём — помощник работает
    admin = Desk(svc, "st_admin")
    (item,) = queue(admin)
    assert item["status"] == "waiting" and item["operator"] == ""
    admin.post(f"/handoffs/{hid}/take")
    assert seen(svc, sid)["operator"] == "Дмитрий"
    Desk(svc, "st_operator").post("/logout")  # чужие разговоры уход другого сотрудника не трогает
    assert seen(svc, sid)["status"] == "active"


# --- Telegram --------------------------------------------------------------------------------------------------------------
class Api:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[int, str]] = []
        self.fail = fail

    async def send_message(self, chat_id: int, message: str) -> None:
        if self.fail:
            raise httpx.ConnectError("нет сети")
        self.sent.append((chat_id, message))


def telegram(svc: Service, api: Api, session_id: str, client_id: str) -> None:
    """Привязанный чат Telegram, в котором идёт этот разговор."""
    from types import SimpleNamespace

    from apps.telegram.links import Binding, LinkStore

    links = LinkStore()
    binding = Binding(client_id, "user_x", "ИП Кравченко", svc.main.access_token, session_id=session_id, telegram_user_id=7)
    links.bind(555, binding)
    links.bind(777, Binding(client_id, "user_x", "ИП Кравченко", svc.main.access_token, session_id="ses_other", telegram_user_id=8))
    svc.app.state.telegram = SimpleNamespace(links=links, bot=SimpleNamespace(api=api, username="bot"), stand=None)


def test_operator_answers_into_the_same_telegram_chat(svc, operator):
    from apps.agent.gateway.demo_data import MAIN

    headers = svc.auth(svc.main.access_token)
    resp = svc.client.post("/v1/chat", json={"message": "Позовите человека", "channel": "telegram"}, headers=headers).json()
    api = Api()
    telegram(svc, api, resp["session_id"], MAIN)
    (item,) = queue(operator)
    assert item["channel"] == "telegram"
    operator.post(f"/handoffs/{item['id']}/take")
    operator.post(f"/handoffs/{item['id']}/messages", {"text": "Здравствуйте"})
    operator.post(f"/handoffs/{item['id']}/return")
    assert api.sent == [(555, "С вами оператор Анна"), (555, "Анна, сотрудник банка: Здравствуйте"), (555, "Разговор снова ведёт помощник")]


def test_whole_way_through_the_bot(tmp_path):
    """Настоящий бот на записанных ответах Telegram: позвал человека, поговорил с сотрудником и вернулся к помощнику — в одном чате."""
    from apps.telegram import install
    from apps.telegram.tests.test_bot import CHAT, TOKEN, FakeTelegram, linked, turn

    s, tg = make_service(tmp_path), FakeTelegram()
    install(s.app, token=TOKEN, transport=httpx.MockTransport(tg.handler), autostart=False)
    with s.client:
        linked(s, tg)
        assert CALLED in turn(s, tg, CHAT, "Позовите человека")[0]
        desk = Desk(s, "st_operator")
        (item,) = queue(desk)
        assert item["channel"] == "telegram"
        desk.post(f"/handoffs/{item['id']}/take")
        desk.post(f"/handoffs/{item['id']}/messages", {"text": "Здравствуйте"})
        assert turn(s, tg, CHAT, "Когда придёт платёж?") == ["Передал сотруднику: Анна ответит здесь."]
        assert [m["text"] for m in desk.get(f"/handoffs/{item['id']}")["messages"] if m["author"] == "client"] == ["Когда придёт платёж?"]
        desk.post(f"/handoffs/{item['id']}/return")
        assert "4 870,40" in turn(s, tg, CHAT, "Сколько у меня денег?")[0].replace(" ", " ")
        sent = [x["text"] for x in tg.sent if x["chat_id"] == CHAT]
        for said in ("С вами оператор Анна", "Анна, сотрудник банка: Здравствуйте", "Разговор снова ведёт помощник"):
            assert said in sent
        assert all("sign/" not in text for text in sent[2:5])  # от сотрудника ссылок на подпись не бывает


def test_silent_telegram_does_not_break_the_answer(svc, operator):
    from apps.agent.gateway.demo_data import MAIN

    headers = svc.auth(svc.main.access_token)
    resp = svc.client.post("/v1/chat", json={"message": "Позовите человека", "channel": "telegram"}, headers=headers).json()
    telegram(svc, Api(fail=True), resp["session_id"], MAIN)
    hid = queue(operator)[0]["id"]
    operator.post(f"/handoffs/{hid}/take")
    assert operator.post(f"/handoffs/{hid}/messages", {"text": "Здравствуйте"})["messages_count"] == 2


def test_web_conversation_does_not_go_to_telegram(svc, operator):
    from apps.agent.gateway.demo_data import MAIN

    sid = svc.chat("Позовите человека")["session_id"]
    api = Api()
    telegram(svc, api, sid, MAIN)
    operator.post(f"/handoffs/{queue(operator)[0]['id']}/take")
    assert api.sent == []


@pytest.mark.parametrize("said", ["позови сотрудника банка", "Хочу поговорить с живым сотрудником банка, если это возможно."])
def test_asking_for_a_person_is_not_called_a_scam(svc, operator, said):
    """Карта покрытия c2, причина 1: к «позови сотрудника банка» приклеивалось «Похоже на обман», а следующий платёж вставал на паузу."""
    r = svc.chat(said)
    assert CALLED in r["summary"] and "обман" not in r["summary"].lower(), r["summary"]
    assert len(queue(operator)) == 1
    r = svc.chat(PAY)
    assert r["kind"] == "confirmation_required" and "обман" not in r["summary"].lower(), r["summary"]
