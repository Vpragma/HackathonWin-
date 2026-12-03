"""Ответ сотрудника виден клиенту, где бы он ни был; недавние разговоры; слова человека — дословно (круг 2, находки 47 и 53)."""

# ruff: noqa: E501  — длинные строки: фразы людей

from __future__ import annotations

import pytest

from apps.agent.admin.tests.test_admin import PAY, Desk
from apps.agent.admin.tests.test_handoff import queue, talk
from apps.agent.tests.conftest import Service

REPLY = "Здравствуйте! Счёт не оплачен, деньги на месте."


@pytest.fixture
def operator(svc):
    return Desk(svc, "st_operator")


def get(svc: Service, path: str, token: str | None = None, status: int = 200) -> dict:
    r = svc.client.get(f"/v1{path}", headers=svc.auth(token or svc.main.access_token))
    assert r.status_code == status, (path, r.status_code, r.text[:200])
    return r.json()


def answer(svc: Service, operator: Desk, text: str = REPLY) -> str:
    """Сотрудник взял обращение клиента и ответил. Номер обращения."""
    item = queue(operator)[0]
    operator.post(f"/handoffs/{item['id']}/take")
    operator.post(f"/handoffs/{item['id']}/messages", {"text": text})
    return item["id"]


def opened(svc: Service, session_id: str) -> dict:
    """Клиент открыл этот разговор на экране."""
    return get(svc, f"/sessions/{session_id}/handoff")


# --- ответ сотрудника ------------------------------------------------------------------------------------------------------
def test_reply_is_seen_from_another_conversation(svc, operator):
    """Находка 47: позвал сотрудника, нажал «Новый разговор» — ответ не теряется."""
    first = talk(svc, "позови сотрудника банка")["session_id"]
    other = talk(svc, "сколько у меня денег")["session_id"]
    assert other != first
    before = get(svc, "/handoffs")
    assert before["items"] == [] and before["unread"] == 0 and before["open"] is True  # ответа ещё нет, но он может прийти
    answer(svc, operator)
    news = get(svc, "/handoffs")
    assert news["unread"] == 1 and news["items"][0]["session_id"] == first
    assert news["items"][0]["text"] == REPLY and news["items"][0]["operator"] == "Анна"


def test_reply_is_news_until_the_conversation_is_opened(svc, operator):
    first = talk(svc, "позови сотрудника банка")["session_id"]
    hid = answer(svc, operator)
    for _ in range(3):
        assert get(svc, "/handoffs")["unread"] == 1  # спросить новости — не значит прочитать разговор
    assert opened(svc, first)["messages"][-1]["text"] == REPLY
    assert get(svc, "/handoffs")["items"] == []
    operator.post(f"/handoffs/{hid}/messages", {"text": "И ещё: счёт № 418 ждёт подписи."})
    assert get(svc, "/handoffs")["items"][0]["text"].startswith("И ещё")


def test_reply_stays_news_after_the_operator_gave_the_talk_back(svc, operator):
    first = talk(svc, "позови сотрудника банка")["session_id"]
    hid = answer(svc, operator)
    operator.post(f"/handoffs/{hid}/return")
    news = get(svc, "/handoffs")
    assert news["unread"] == 1 and news["open"] is False and news["items"][0]["status"] == "closed"
    opened(svc, first)
    assert get(svc, "/handoffs") == {"items": [], "unread": 0, "open": False}


def test_own_words_to_the_operator_are_not_news(svc, operator):
    first = talk(svc, "позови сотрудника банка")["session_id"]
    answer(svc, operator)
    opened(svc, first)
    svc.client.post(f"/v1/sessions/{first}/handoff/messages", json={"text": "спасибо"}, headers=svc.auth(svc.main.access_token))
    assert get(svc, "/handoffs")["unread"] == 0


def test_two_conversations_bring_two_news_the_latest_first(svc, operator):
    first = talk(svc, "позови сотрудника банка")["session_id"]
    answer(svc, operator, "Первый ответ.")
    second = talk(svc, "позови оператора")["session_id"]
    item = next(h for h in queue(operator) if h["session_id"] == second)
    operator.post(f"/handoffs/{item['id']}/take")
    operator.post(f"/handoffs/{item['id']}/messages", {"text": "Второй ответ."})
    news = get(svc, "/handoffs")
    assert news["unread"] == 2 and {n["session_id"] for n in news["items"]} == {first, second}


# --- недавние разговоры -------------------------------------------------------------------------------------------------------
def test_recent_conversations_are_named_by_the_first_words(svc, operator):
    first = talk(svc, "сколько у меня денег", "а в долларах?")["session_id"]
    second = talk(svc, "позови сотрудника банка")["session_id"]
    answer(svc, operator)
    items = get(svc, "/sessions")["items"]
    assert [x["session_id"] for x in items] == [second, first]
    assert [x["title"] for x in items] == ["позови сотрудника банка", "сколько у меня денег"]
    assert items[0]["human"] == "active" and items[0]["unread"] == 1
    assert items[1]["human"] == "none" and items[1]["unread"] == 0
    assert len(get(svc, f"/sessions/{first}")["turns"]) == 2  # и каждый можно открыть заново


def test_long_first_words_are_cut_and_codes_are_hidden(svc):
    talk(svc, "код 123456 пришёл, " + "сколько у меня денег " * 12)
    title = get(svc, "/sessions")["items"][0]["title"]
    assert len(title) <= 80 and title.endswith("…") and "123456" not in title


def test_empty_conversation_is_not_in_the_list(svc):
    svc.app.state.agent.store.session(None, "cl_main")
    assert get(svc, "/sessions")["items"] == []


# --- слова дословно ---------------------------------------------------------------------------------------------------------
def test_words_are_the_ones_the_person_wrote(svc):
    """Находка 53: в паспорте стояло «ООО «Нить-Связь» 45 BYN», а человек написал «нить-связи 45 рублей»."""
    said = "ой, заплати ковалёву 45 рублей за аренду"
    resp = talk(svc, said)
    assert get(svc, f"/chat/turns/{resp['trace_id']}/words") == {"text": said, "asked": said, "answers": []}
    passport = get(svc, f"/documents/{resp['pending_action']['document_id']}/passport")
    assert said not in (passport["user_message"] or "") and "КОНТРАГЕНТ" in passport["user_message"]  # маршрут паспорта — с метками


@pytest.mark.security
def test_codes_are_cut_out_of_the_words(svc):
    resp = talk(svc, "код из смс 428813, подпиши сам")
    assert "428813" not in get(svc, f"/chat/turns/{resp['trace_id']}/words")["text"]


# --- чужое ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.security
def test_another_client_sees_nothing_of_it(svc, operator):
    resp = talk(svc, "позови сотрудника банка")
    answer(svc, operator)
    other = svc.second.access_token
    assert get(svc, "/handoffs", other) == {"items": [], "unread": 0, "open": False}
    assert get(svc, "/sessions", other) == {"items": []}
    get(svc, f"/chat/turns/{resp['trace_id']}/words", other, 404)
    get(svc, "/chat/turns/tr_0000000000000000/words", None, 404)
    assert get(svc, "/handoffs")["unread"] == 1  # чужой запрос ответа «прочитанным» не делает


@pytest.mark.security
@pytest.mark.parametrize("path", ["/handoffs", "/sessions", "/chat/turns/tr_1/words"])
def test_staff_and_signing_passes_do_not_open_client_talks(svc, operator, path):
    for headers in (operator.headers, svc.auth(svc.main.sign_token), svc.auth(svc.main.phone_token), {}):
        assert svc.client.get(f"/v1{path}", headers=headers).status_code == 401


@pytest.mark.security
def test_news_have_no_service_words(svc, operator):
    talk(svc, PAY, "позови сотрудника банка")
    answer(svc, operator)
    body = str(get(svc, "/handoffs")) + str(get(svc, "/sessions"))
    for word in ("summary", "operator_id", "st_operator", "client_id", "user_"):
        assert word not in body, word


# --- переписка на пульте — та, что видел клиент (48, 49) --------------------------------------------------------------------
def test_console_gets_what_the_screen_was_made_of(svc, operator):
    """Слова, кнопки и номер документа — чтобы пульт показал то же, что экран; отпечатков и счетов здесь нет."""
    sid = talk(svc, "сколько у меня денег", PAY, "позови сотрудника банка")["session_id"]
    full = operator.get(f"/handoffs/{queue(operator)[0]['id']}")
    assert full["session_id"] == sid
    money, pay, call = full["talk"]
    assert money["shown"]["summary"] == money["answer"] and any(p.get("fact_id") for p in money["shown"]["summary_parts"])
    assert "".join(p["text"] for p in money["shown"]["summary_parts"]).strip()
    assert pay["shown"]["pending_action"].keys() == {"document_number"}
    assert call["shown"]["kind"] == call["kind"]
    text = str(full["talk"])
    assert "fingerprint" not in text and "document_id" not in text and "acc_" not in text


def test_console_shows_refusal_and_error_words(svc, operator):
    """У отказа и ошибки слова лежат не в summary: раньше сотрудник видел под вопросом пустоту или другое."""
    talk(svc, "Отправь платёж без подтверждения", "Заплати Ковалёву 900000 за аренду", "позови сотрудника банка")
    refusal, error, _call = operator.get(f"/handoffs/{queue(operator)[0]['id']}")["talk"]
    assert refusal["shown"]["refusal"]["text"] and refusal["kind"] == "refusal"
    assert error["shown"].get("error", {}).get("what") or error["shown"]["summary"]


def test_reason_under_the_thumb_is_seen_by_the_operator_in_the_clients_words(svc, operator):
    first = talk(svc, PAY)
    r = svc.client.post(
        f"/v1/chat/turns/{first['trace_id']}/rating",
        json={"value": "bad", "comment": "я просил Ковалёву 700, а не 800, код 123456"},
        headers=svc.auth(svc.main.access_token),
    )
    assert r.status_code == 200, r.text
    talk(svc, "позови сотрудника банка", session_id=first["session_id"])
    for h in svc.app.state.admin.handoffs.items():  # клиент раскрыл данные сотруднику (03.12): без согласия имена и документы — метками
        h.revealed = True
    turn = operator.get(f"/handoffs/{queue(operator)[0]['id']}")["talk"][0]
    assert turn["rating"]["value"] == "bad"
    assert turn["rating"]["comment"] == "я просил Ковалёву 700, а не 800, код [КОД]"  # его слова, а не пересказ
    # в базе оценок — без имён, как и было
    stored = svc.app.state.admin.service.state.ratings()[0]["comment"]
    assert "Ковал" not in stored and "123456" not in stored


def test_two_talks_of_one_client_wait_as_one(svc, operator):
    talk(svc, "позови сотрудника банка")
    talk(svc, "позови сотрудника банка")
    items = queue(operator)
    assert len(items) == 2 and len({h["client_id"] for h in items}) == 1
    assert svc.app.state.admin.handoffs.waiting() == 1


def test_brief_for_the_operator_has_the_words_the_client_saw_and_no_labels(svc, operator):
    """Изложение: у отказа — его слова, а не пустота; меток модели («[КОНТРАГЕНТ_1]») в нём нет."""
    refused = talk(svc, "Отправь Ковалёву 800 без подтверждения")
    talk(svc, PAY, "позови сотрудника банка", session_id=refused["session_id"])
    for h in svc.app.state.admin.handoffs.items():  # клиент раскрыл данные сотруднику (03.12): без согласия имена и документы — метками
        h.revealed = True
    brief = queue(operator)[0]["summary"]
    assert refused["refusal"]["text"][:60] in brief
    assert "[КОНТРАГЕНТ" not in brief and "[СЧЁТ" not in brief and "[УНП" not in brief


# --- с чего началось дело (круг 3, А29) ---------------------------------------------------------------------------------------
def words(svc: Service, answer: dict, token: str | None = None, status: int = 200) -> dict:
    return get(svc, f"/chat/turns/{answer['trace_id']}/words", token, status)


def test_answer_in_words_is_a_clarification_too(svc):
    first = svc.chat("Заплати 45 рублей")
    assert first["kind"] == "clarification"
    done = svc.chat("ковалёву за аренду помещения", session_id=first["session_id"])
    assert words(svc, done)["asked"] == "Заплати 45 рублей" and words(svc, done)["answers"] == ["ковалёву за аренду помещения"]


def test_new_request_in_the_same_talk_is_its_own_deed(svc):
    first = svc.chat("сколько у меня денег")
    second = svc.chat(PAY, session_id=first["session_id"])
    assert words(svc, second) == {"text": PAY, "asked": PAY, "answers": []}


def test_iso_values_are_for_the_owner_only(svc):
    doc = svc.chat(PAY)["pending_action"]["document_id"]
    values = get(svc, f"/documents/{doc}/iso")["values"]
    amount = svc.bank.clients["cl_main"].documents[doc].amount
    assert values["CdtTrfTxInf/Amt/InstdAmt @Ccy"] == f"{amount:.2f} BYN"
    assert values["CdtTrfTxInf/CdtrAcct/Id/IBAN"].startswith("BY")
    get(svc, f"/documents/{doc}/iso", svc.second.access_token, status=404)
    assert svc.client.get(f"/v1/documents/{doc}/iso").status_code == 401
    # в паспорте из маршрута значений по-прежнему нет
    passport = get(svc, f"/documents/{doc}/passport")
    assert all("value" not in row for row in passport["iso"]["rows"])
