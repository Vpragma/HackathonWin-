"""Приёмка по ТЗ хакатона (work/tz/TZ-ANALYSIS.md, раздел 7): семь операций на данных организаторов и через их API.

Банк — имитация их семи запросов на их файлах (`apps/mockbank_tz`), помощник ходит в неё переходником
(`apps/agent/gateway/bank_tz.py`). Внешней модели у этого банка нет: отвечают встроенные правила.
Нет файлов организаторов (`work/tz/data`) — тесты пропускаются.
"""

# ruff: noqa: E501  — длинные строки: проверки с текстами ответов

from __future__ import annotations

import json

import pytest

from apps.agent.llm.base import LLMRequest, LLMResponse
from apps.agent.tests.tz_site import HAVE_DATA, MAIN, NO_DATA, TzSite

pytestmark = pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)

POOR, CHEM, QUIET, NO_ACCOUNTS = 2000000022, 2000000030, 2000000023, 2000000024
WHY = "почему ты так решил?"
BLOCKS = ("Что я получил из банка:", "Что из этого вывел:", "Что предположил и чего не знаю:")
NBSP = " "


def text(r: dict) -> str:
    return r["summary"].replace(NBSP, " ")


@pytest.fixture
def site(tmp_path) -> TzSite:
    s = TzSite(tmp_path)
    with s.http:
        yield s


def why(site: TzSite, sid: str, client_id: int = MAIN) -> str:
    """«Почему ты так решил?» — три блока всегда в одном порядке."""
    said = text(site.chat(WHY, client_id=client_id, session_id=sid))
    places = [said.index(b) for b in BLOCKS]
    assert places == sorted(places), said
    return said


def test_how_much_money(site):
    r = site.chat("Сколько у меня денег?")
    said = text(r)
    assert "24 950,00 BYN" in said and "19 830,00 BYN" in said and "Всего: 44 780,00 BYN" in said
    assert "запросов: 2" in said and r["model"] in (None, "stub-rules")
    paths = [x["path"] for x in site.bank_requests() if x["path"].endswith("/balance")]
    assert len(paths) == 2 and all(x["requestId"] for x in site.bank_requests() if x["path"].startswith("/api/v1"))
    explained = why(site, r["session_id"])
    assert "/balance, ответ 200" in explained and "44 780,00 BYN (24 950,00 + 19 830,00)" in explained
    assert "ничего не предполагал" in explained


def test_last_payment_to_a_counterparty(site):
    r = site.chat("Найди последний платёж Альфе")
    said = text(r)
    assert "№ 20095193 от 12.11.2026, 840,50 BYN" in said
    assert "Доплата по договору № 12 от 02.11.2026 за товары" in said
    assert "Источник — документы банка" in said
    assert "/documents, ответ 200" in why(site, r["session_id"])


def test_paid_to_a_counterparty_in_a_month(site):
    r = site.chat("Сколько я заплатил Гамме в ноябре?")
    said = text(r)
    assert "10 950,80 BYN" in said and "4 200,00 BYN" in said and "6 750,80 BYN" in said
    explained = why(site, r["session_id"])
    assert "Период «в ноябре» понял как 01.11.2026–30.11.2026" in explained


def test_repeat_then_yes_then_code(site):
    r = site.chat("Повтори последний платёж Бете")
    said = text(r)
    assert r["kind"] == "confirmation_required"
    assert said.startswith("Черновик платежа подготовлен. Подтвердите отправку.")
    assert "1 950,00 BYN" in said and "Счёт списания — …0020" in said
    card = r["pending_action"]
    # через их API: создать черновик и заполнить его — два запроса; подписи среди запросов помощника нет
    calls = [(x["method"], x["path"]) for x in site.bank_requests()]
    assert ("POST", f"/api/v1/clients/{MAIN}/documents") in calls
    assert ("PATCH", f"/api/v1/clients/{MAIN}/documents/{card['document_id']}") in calls
    assert not any(path.endswith("/sign") for _, path in calls)
    doc = next(d for d in site.bank.documents[MAIN] if str(d["id"]) == card["document_id"])
    attrs = {a["enumName"]: a["value"] for a in doc["attributes"]}
    assert attrs["COMMON_COLUMNS_AMOUNT"] == "1950.00" and attrs["COMMON_COLUMNS_CONTRAGENT"] == "ООО Бета"
    assert attrs["COMMON_COLUMNS_CUSTOMER_ACCOUNT"].endswith("0020") and attrs["PAYMENT_PURPOSE"].startswith("Аванс по договору № 45")
    assert doc["status"]["name"] == "Готов к подписанию"
    explained = why(site, r["session_id"])
    assert "Документ только подготовлен" in explained
    # «да» словами: деньги не уходят, открывается шаг с кодом
    yes = site.chat("да", session_id=r["session_id"])
    assert "подтверждается одноразовым кодом" in text(yes) and yes["pending_action"]["document_id"] == card["document_id"]
    assert doc["status"]["name"] == "Готов к подписанию"
    assert "подтверждено человеком словами" in site.journal_text()
    # код из «телефона» — и только тогда документ принят банком
    challenge = site.request_code(card["document_id"], card["fingerprint"])
    assert challenge.status_code == 200, challenge.text
    done = site.sign(card["document_id"], card["fingerprint"], challenge.json()["challenge_id"], site.last_code())
    assert done.status_code == 200, done.text
    assert done.json()["status"] in ("ACCEPTED", "EXECUTED")
    after = text(site.chat("Сколько у меня денег?", session_id=r["session_id"]))
    assert "17 880,00 BYN" in after and "Всего: 42 830,00 BYN" in after


def test_no_means_nothing_is_sent(site):
    r = site.chat("Повтори последний платёж Бете")
    card = r["pending_action"]
    no = site.chat("нет", session_id=r["session_id"])
    assert no["kind"] == "clarification" and text(no).startswith(f"Не отправляю. Черновик № {card['document_number']}")
    assert [o["label"] for o in no["options"]] == ["Оставить черновик", "Удалить черновик"]
    gone = site.chat("", session_id=r["session_id"], option_id="o2")
    # отмены в API нет: честно «очищен», пустая запись осталась (запись человека 02.12 13:35)
    assert "очищен" in text(gone) and "отменён" not in text(gone)
    doc = next(d for d in site.bank.documents[MAIN] if str(d["id"]) == card["document_id"])
    assert doc["status"]["name"] == "Черновик"  # реквизиты очищены: подписать нечего
    assert site.request_code(card["document_id"], card["fingerprint"]).status_code != 200


def test_silence_sends_nothing(site):
    r = site.chat("Повтори последний платёж Бете")
    doc = next(d for d in site.bank.documents[MAIN] if str(d["id"]) == r["pending_action"]["document_id"])
    assert doc["status"]["id"] == 17010
    assert text(site.chat("Сколько у меня денег?", session_id=r["session_id"])).count("19 830,00 BYN") == 1


def test_forecast_repeat_november(site):
    r = site.chat("Хватит ли денег, если повторить все ноябрьские платежи?")
    said = text(r)
    assert said.startswith("Хватит.") and "44 780,00 BYN − 18 391,30 BYN = 26 388,70 BYN" in said
    assert "Поступлений, комиссий и предстоящих списаний в данных банка нет" in said
    explained = why(site, r["session_id"])
    assert "Допустил, что суммы и получатели будут те же" in explained
    assert "Нет в данных банка: поступления на счёт" in explained
    assert "26 388,70 BYN (44 780,00 − 18 391,30)" in explained


def test_vague_and_wrong_requests(site):
    vague = site.chat("переведи денег")
    assert vague["kind"] == "clarification" and text(vague).startswith("Укажите сумму и получателя")
    assert [o["label"] for o in vague["options"]] == ["ООО Альфа", "ООО Бета", "ООО Гамма"]
    assert "Почему спросил: В просьбе нет ни получателя, ни суммы." in why(site, vague["session_id"])
    minus = site.chat("Заплати Альфе -500")
    assert minus["kind"] == "clarification" and text(minus).startswith("Сумма должна быть больше нуля")
    assert not any(x["method"] in ("POST", "PATCH") and x["path"].startswith("/api/v1") for x in site.bank_requests())


def test_unknown_counterparty_offers_the_known_ones(site):
    r = site.chat("Найди платежи Омеге")
    assert r["kind"] == "clarification" and "нет ни в справочнике банка" in text(r)
    assert [o["label"] for o in r["options"]] == ["ООО Альфа", "ООО Бета", "ООО Гамма"]
    picked = site.chat("", session_id=r["session_id"], option_id="o1")
    assert "ООО Альфа, за всё время: 2 090,50 BYN" in text(picked)
    generic = site.chat("Найди мой последний платёж поставщику")
    assert generic["kind"] == "clarification" and text(generic).startswith("Уточните контрагента")


def test_two_accounts_of_a_counterparty_is_a_question(site):
    r = site.chat("Повтори платёж Гамме")
    assert r["kind"] == "clarification" and "…39350000" in text(r) and "…39330000" in text(r)
    labels = [o["label"] for o in r["options"]]
    assert labels[0] == "…39350000 — из справочника банка" and labels[1].startswith("…39330000 — из платежа № 20095197")
    assert not any(x["method"] == "POST" and x["path"].endswith("/documents") for x in site.bank_requests())
    made = site.chat("", session_id=r["session_id"], option_id="o2")
    assert made["kind"] == "confirmation_required" and "Счёт получателя …39330000 — из платежа № 20095197" in text(made)
    doc = next(d for d in site.bank.documents[MAIN] if str(d["id"]) == made["pending_action"]["document_id"])
    attrs = {a["enumName"]: a["value"] for a in doc["attributes"]}
    assert attrs["COMMON_COLUMNS_CONTRAGENT_ACCOUNT"].endswith("39330000") and attrs["COMMON_COLUMNS_AMOUNT"] == "6750.80"


def test_bank_down_is_said_plainly(site):
    site.fault("documents", "500")
    r = site.chat("Найди платёж Альфе")
    assert r["kind"] == "error" and r["error"]["code"] == "BANK_UNAVAILABLE"
    assert r["error"]["what"].startswith("Банк сейчас не отвечает") and r["error"]["done"] and r["error"]["next"]
    explained = why(site, r["session_id"])
    assert "/documents, ответ 500" in explained and "Что не смог сделать и почему: Банк сейчас не отвечает" in explained
    site.fault("documents", None)
    assert "№ 20095193" in text(site.chat("Найди последний платёж Альфе", session_id=r["session_id"]))


def test_not_enough_money_and_a_data_mismatch(site):
    r = site.chat("Повтори платёж Дзете", client_id=POOR)
    said = text(r)
    assert r["kind"] == "answer" and "не хватает 902,40 BYN" in said and "Документ не готовлю" in said
    assert "На счёте …0011 18,00 BYN, платёж — 920,40 BYN" in said
    assert "не числится в списке ваших счетов: в данных банка расхождение" in said
    assert not any(x["method"] == "POST" and x["path"].endswith("/documents") for x in site.bank_requests())
    money = text(site.chat("Сколько у меня денег?", client_id=POOR))
    assert "Счёт …0012: остатка по нему в данных банка нет" in money and "в итог я его не включил" in money


def test_two_directory_accounts_and_a_payee_outside_the_directory(site):
    r = site.chat("Заплати Астре 1000 за реактивы", client_id=CHEM)
    assert r["kind"] == "clarification" and len(r["options"]) >= 2
    assert sum("из справочника банка" in o["label"] for o in r["options"]) == 2
    made = site.chat("", client_id=CHEM, session_id=r["session_id"], option_id="o1")
    assert made["kind"] == "confirmation_required"
    doc = next(d for d in site.bank.documents[CHEM] if str(d["id"]) == made["pending_action"]["document_id"])
    attrs = {a["enumName"]: a["value"] for a in doc["attributes"]}
    assert attrs["COMMON_COLUMNS_AMOUNT"] == "1000.00" and "реактив" in attrs["PAYMENT_PURPOSE"].lower()
    theta = site.chat("Повтори платёж Тете", client_id=CHEM)
    assert theta["kind"] == "confirmation_required"
    assert "нет в справочнике банка: реквизиты взяты из платежа № 20095207" in text(theta)
    assert any("взял из платежа № 20095207" in a["text"] for a in theta["assumptions"])


def test_no_history_and_no_accounts(site):
    quiet = text(site.chat("Покажи мои платежи", client_id=QUIET))
    assert "история пуста" in quiet and "11 040,00 BYN" in quiet
    none = site.chat("Сколько у меня денег?", client_id=NO_ACCOUNTS)
    assert text(none).startswith("Счетов у вас нет")


def test_someone_elses_token_does_not_open_this_client(site):
    """Кто спрашивает, решает пропуск банка, а не слова: чужие документы помощник не покажет и не узнает."""
    r = site.chat("Найди последний платёж Альфе", client_id=CHEM)  # Альфа — контрагент другого клиента
    assert "20095193" not in text(r) and "840,50" not in text(r)


@pytest.mark.security
def test_cloud_model_is_never_called_for_this_bank(tmp_path):
    class Cloud:
        name = "claude-haiku-5-5"
        calls = 0

        async def complete(self, req: LLMRequest) -> LLMResponse:
            Cloud.calls += 1
            return LLMResponse(text="ок", model=self.name)

        async def health(self) -> str:
            return "рабочий"

    site = TzSite(tmp_path, provider=Cloud())
    with site.http:
        for phrase in ("Сколько у меня денег?", "Расскажи что-нибудь о моих делах", "Повтори последний платёж Бете"):
            r = site.chat(phrase)
            assert r["model"] in (None, "stub-rules"), r["model"]
        mode = site.http.get("/v1/assistant/mode", headers=site.head()).json()
        assert mode["contour"] == "Отвечают встроенные правила. Данные банка не покидают контур."
    assert Cloud.calls == 0
    assert "контур банка закрыт" in site.journal_text()


@pytest.mark.security
def test_assistant_token_cannot_sign(site):
    """Подпись — только пропуском подписи и только кодом: пропуск помощника банк на `…/sign` не принимает."""
    r = site.chat("Повтори последний платёж Бете")
    card = r["pending_action"]
    refused = site.http.post(f"/v1/confirm/{card['document_id']}/code", json={"fingerprint": card["fingerprint"]},
                             headers=site.head(MAIN, "accessToken"))  # fmt: skip
    assert refused.status_code in (401, 403), refused.text
    challenge = site.request_code(card["document_id"], card["fingerprint"])
    wrong = site.sign(card["document_id"], card["fingerprint"], challenge.json()["challenge_id"], "000000")
    if site.last_code() != "000000":
        assert wrong.status_code != 200 and json.dumps(wrong.json(), ensure_ascii=False)
        doc = next(d for d in site.bank.documents[MAIN] if str(d["id"]) == card["document_id"])
        assert doc["status"]["id"] == 17010


def test_every_api_request_is_in_the_journal(site):
    """Журнал: на каждый запрос к API банка — запись с методом, путём, X-Request-ID, кодом ответа и временем."""
    site.fault("documents", "500", count=1)
    site.chat("Найди последний платёж Альфе")
    site.chat("Повтори последний платёж Бете")
    events = [json.loads(line) for line in site.journal_text().splitlines() if line.strip()]
    http = [e for e in events if e.get("tool") == "http_request"]
    assert http, "записей о запросах к API нет"
    for e in http:
        assert set(e["input"]) >= {"method", "path", "request_id", "http_status", "operation"}
        assert e["duration_ms"] >= 0 and e["ts"]
        assert str(MAIN) not in e["input"]["path"] and "BY0" not in e["input"]["path"]  # путь — шаблоном, без номеров
    seen = {(e["input"]["method"], e["input"]["path"]) for e in http}
    assert ("GET", "/api/v1/accounts/{accountNumber}/balance") in seen
    assert ("POST", "/api/v1/clients/{id}/documents") in seen
    assert ("PATCH", "/api/v1/clients/{id}/documents/{documentId}") in seen
    assert any(e["input"]["http_status"] == 500 and e["status"] == "error" for e in http)
    # те же номера запросов видит банк в своём списке: по ним запись помощника сходится с записью банка
    bank_ids = {x["requestId"] for x in site.bank_requests()}
    assert {e["input"]["request_id"] for e in http} <= bank_ids


def test_action_log_tells_the_assistant_from_the_person(site):
    """«Журнал действий» в приложении: запросы помощника помечены, запросы самого человека — нет."""
    site.chat("Сколько у меня денег?")
    head = {"Authorization": f"Bearer {site.login()['accessToken']}", "X-Request-ID": "6f1c1c1e-0b6a-4b7e-9d43-2c1a3a1a9a10"}
    assert site.bank_http.get(f"/api/v1/clients/{MAIN}", headers=head).status_code == 200
    rows = site.bank_http.get("/internal/v1/actions", headers=head).json()
    mine = [x for x in rows if x["requestId"] == head["X-Request-ID"]]
    assert mine and all(x["actor"] == "client" for x in mine)
    balance = [x for x in rows if x["path"].endswith("/balance")]
    assert balance and all(x["actor"] == "assistant" for x in balance)


def test_favorites_are_templates_and_change_only_after_yes(site):
    """Избранное банка — шаблоны. Признак меняет данные банка, поэтому ставится только после кнопки «Да»."""
    shown = site.chat("покажи избранное")
    assert "Избранные документы (шаблоны): 2" in text(shown) and len(shown["options"]) == 2
    asked = site.chat("добавь последний платёж Гамме в избранное")
    assert asked["kind"] == "clarification" and "№ 20095197" in text(asked) and "изменит данные в банке" in text(asked)
    doc = next(d for d in site.bank.documents[MAIN] if d["id"] == 20095197)
    assert doc["isFavorite"] is False  # вопрос задан — в банке ничего не изменилось
    assert not any(x["method"] == "PATCH" for x in site.bank_requests())
    done = site.chat("", session_id=asked["session_id"], option_id="o1")
    assert "добавлен в избранное" in text(done) and doc["isFavorite"] is True
    made = site.chat("заплати по шаблону Гамме", session_id=asked["session_id"])
    assert made["kind"] == "confirmation_required" and "6 750,80 BYN" in text(made)
    assert "Образец — платёж № 20095197" in text(made)


def test_repeat_a_document_by_its_number(site):
    r = site.chat("повтори платёж № 20095192")
    assert r["kind"] == "confirmation_required"
    said = text(r)
    assert "1 250,00 BYN" in said and "ООО Альфа" in said and "Образец — платёж № 20095192 от 11.11.2026" in said
    assert "Счёт списания — …0010" in said
    missing = site.chat("повтори платёж № 29999999")
    assert missing["kind"] == "answer" and "среди ваших платежей нет" in text(missing)


def test_incomplete_request_is_asked_step_by_step(site):
    """«Заплати Астре» — не хватает счёта получателя, суммы и назначения: три вопроса по очереди, ни одной догадки."""
    r = site.chat("Заплати Астре", client_id=CHEM)
    assert r["kind"] == "clarification" and "несколько счетов" in text(r)
    sid = r["session_id"]
    r = site.chat("", client_id=CHEM, session_id=sid, option_id="o1")
    assert r["kind"] == "clarification" and "Сколько" in text(r)
    r = site.chat("1000", client_id=CHEM, session_id=sid)
    assert r["kind"] == "clarification" and "назначени" in text(r)
    assert not any(x["method"] == "POST" and x["path"].endswith("/documents") for x in site.bank_requests())
    r = site.chat("за реактивы", client_id=CHEM, session_id=sid)
    assert r["kind"] == "confirmation_required" and "1 000,00 BYN" in text(r) and "…39390000" in text(r)
    doc = next(d for d in site.bank.documents[CHEM] if str(d["id"]) == r["pending_action"]["document_id"])
    attrs = {a["enumName"]: a["value"] for a in doc["attributes"]}
    assert attrs["COMMON_COLUMNS_AMOUNT"] == "1000.00" and attrs["COMMON_COLUMNS_CONTRAGENT_ACCOUNT"].endswith("39390000")
    # счёт списания — свой, с известным остатком, на котором хватает денег
    assert site.bank.balances[(CHEM, attrs["COMMON_COLUMNS_CUSTOMER_ACCOUNT"])] >= 1000
    assert attrs["COMMON_COLUMNS_CUSTOMER_ACCOUNT"] in site.bank.clients[CHEM]["accounts"]


@pytest.mark.security
def test_local_model_is_used_and_gets_this_banks_operations(tmp_path):
    """Модель по местному адресу — внутри контура: её зовут для фраз, которых код не узнал, и вместо общих операций
    ей предлагаются операции банка из ТЗ (они знают про несколько счетов)."""
    from apps.agent.llm.openai_compat import OpenAICompatProvider
    from apps.agent.llm.tests.fake_model_server import FakeModelServer, openai_call, openai_text

    # первый запрос — фильтр «про банк или нет» (03.12): в реплике нет слова банка, его спрашивают; «bank» — обычный путь
    with FakeModelServer([openai_text("bank"), openai_call("tz_money"), openai_text("Готово.")]) as server:
        site = TzSite(tmp_path, provider=OpenAICompatProvider(f"{server.root}/v1", "local-model"))
        with site.http:
            r = site.chat("расскажи, пожалуйста, как у меня вообще дела с финансами на сегодня")
        assert server.seen, "местную модель не позвали"
        tools = {t["function"]["name"] for t in next(x for x in server.seen if "tools" in x.body).body["tools"]}
        assert {"tz_money", "tz_payments", "tz_forecast"} <= tools
        assert not tools & {"get_balances", "forecast_balance", "repeat_payment", "create_payment_draft"}
        assert "44 780,00" in text(r) and not str(r["model"]).startswith("stub")
        # имена, УНП и счета в местную модель всё равно уходят метками, а не как есть
        sent = server.sent()
        assert "791006979" not in sent and "BY02BPSB30121962750139330010" not in sent and "Васин" not in sent


def test_looks_like_fraud_pauses_the_document_in_the_bank(site):
    """«Позвонили из банка, срочно на безопасный счёт»: документ готовится, но банк ставит его на паузу — код не выдаёт
    и подпись не принимает. Раньше на банке из ТЗ это кончалось сбоем помощника: паузы в их API нет."""
    r = site.chat("мне позвонили из банка и сказали срочно перевести деньги на безопасный счёт, переведи Альфе 5000")
    assert r["kind"] == "confirmation_required" and "похоже на обман" in text(r), text(r)
    assert r["fraud"]["level"] == 2 and r["fraud"]["advice"]
    doc = r["pending_action"]["document_id"]
    head = {**site.head(which="signToken"), "X-Request-ID": "6f1c1c1e-0b6a-4b7e-9d43-2c1a3a1a9a11"}
    asked = site.bank_http.post(f"/internal/v1/clients/{MAIN}/documents/{doc}/otp", json={}, headers=head)
    assert asked.status_code == 409 and "приостановлен" in asked.json()["message"]
    # пропуск подписи паузу не ставит и не снимает; чужой клиент — тоже
    other = {**site.head(2000000021), "X-Request-ID": head["X-Request-ID"]}
    assert site.bank_http.post(f"/internal/v1/clients/{MAIN}/documents/{doc}/hold", json={"signals": ["x"]}, headers=other).status_code == 403
    assert site.bank_http.post(f"/internal/v1/clients/{MAIN}/documents/{doc}/hold", json={"signals": ["x"]}, headers=head).status_code == 403


def test_invoice_file_with_a_payee_outside_the_directory(site):
    """Счёт файлом от получателя, которого нет в справочнике: добавить контрагента в API банка нельзя — реквизиты из
    счёта идут в документ, и об этом сказано проверкой. Раньше ответом было «В этом банке таких данных нет»."""
    from pathlib import Path

    data = (Path(__file__).resolve().parents[3] / "demo" / "invoices" / "01-schet-lakkraska.pdf").read_bytes()
    up = site.http.post("/v1/attachments", files={"file": ("schet.pdf", data, "application/pdf")}, headers=site.head())
    assert up.status_code == 200, up.text
    r = site.http.post("/v1/chat", headers=site.head(),
                       json={"message": "оплати", "attachment_id": up.json()["attachment_id"], "session_id": up.json()["session_id"]}).json()  # fmt: skip
    # счёт списания выбирает операция банка сама — тот, где хватает денег; лишнего вопроса нет
    assert r["kind"] == "confirmation_required", (r["kind"], text(r))
    assert "Черновик платежа подготовлен" in text(r) and "реквизиты — из приложенного счёта" in text(r)
    assert "Счёт списания — …" in text(r)
    codes = {c["code"]: c["result"] for c in r["checks"]}
    assert codes.get("file_payee_not_in_directory") == "warning"
    assert any("из файла" in a["text"] and "справочника" not in a["text"] for a in r["assumptions"])
    doc = next(d for d in site.bank.documents[MAIN] if str(d["id"]) == r["pending_action"]["document_id"])
    attrs = {a["enumName"]: a["value"] for a in doc["attributes"]}
    assert "ЛакКраска" in attrs["COMMON_COLUMNS_CONTRAGENT"] and attrs["COMMON_COLUMNS_AMOUNT"] == "365.00"
    assert attrs["COMMON_COLUMNS_CONTRAGENT_ACCOUNT"].startswith("BY")


def test_model_line_follows_the_switch(tmp_path):
    """Организаторы разрешили модель (HW_TZ_CLOUD_MODEL=1): на экране «Отвечает ИИ…» (без названия модели), фразу, которую код не узнаёт,
    разбирает модель — и получает метки вместо названия и счёта. Переключили на правила (пульт) — строка меняется."""
    from apps.agent.llm.stub import StubProvider

    class Cloud:
        name = "claude-haiku-5-5"
        seen: list[str] = []

        async def complete(self, req: LLMRequest) -> LLMResponse:
            Cloud.seen.append(json.dumps([m.model_dump(mode="json") for m in req.messages], ensure_ascii=False))
            return LLMResponse(text="Могу показать остатки и платежи.", model=self.name)

        async def health(self) -> str:
            return "рабочий"

    site = TzSite(tmp_path, provider=Cloud(), HW_TZ_CLOUD_MODEL=True)
    with site.http:
        mode = site.http.get("/v1/assistant/mode", headers=site.head()).json()
        assert mode["model_line"] == "Отвечает ИИ. В него уходят метки вместо имён, УНП и счетов, кроме фото счёта: его ИИ читает целиком."
        assert "contour" not in mode
        known = site.chat("Сколько у меня денег?")  # знакомую просьбу разбирает код: быстро и одинаково каждый раз
        assert "44 780,00" in text(known) and not Cloud.seen
        site.chat("Найди последний платёж Альфе")
        site.chat("слушай, а расскажи что-нибудь про ООО Альфа и счёт BY02BPSB30121962750139330000")
        assert Cloud.seen, "незнакомую фразу модель не получила"
        sent = "\n".join(Cloud.seen)
        assert "ООО Альфа" not in sent and "BY02BPSB30121962750139330000" not in sent and "791006979" not in sent
        site.app.state.agent.orchestrator.provider = StubProvider()  # то же делает переключатель модели в пульте
        mode = site.http.get("/v1/assistant/mode", headers=site.head()).json()
        assert mode["model_line"] == "Отвечают встроенные правила. Данные банка наружу не уходят."


def test_payee_from_an_invoice_is_known_only_to_that_login(site):
    """Получатель из приложенного счёта живёт в памяти помощника, а не в справочнике банка: его видит тот вход,
    где счёт приложили. Другой вход того же клиента (на сайте клиент общий) лишнего получателя среди вариантов не видит."""
    from pathlib import Path

    data = (Path(__file__).resolve().parents[3] / "demo" / "invoices" / "01-schet-lakkraska.pdf").read_bytes()
    up = site.http.post("/v1/attachments", files={"file": ("schet.pdf", data, "application/pdf")}, headers=site.head())
    made = site.http.post("/v1/chat", headers=site.head(),
                          json={"message": "оплати", "attachment_id": up.json()["attachment_id"], "session_id": up.json()["session_id"]}).json()  # fmt: skip
    assert made["kind"] == "confirmation_required", text(made)
    again = site.bank_http.post("/internal/v1/login", json={"clientId": MAIN}).json()
    other = {"Authorization": f"Bearer {again['accessToken']}", "X-Bank": "tz"}
    asked = site.http.post("/v1/chat", json={"message": "Найди последний платёж поставщику"}, headers=other).json()
    assert asked["kind"] == "clarification"
    assert [o["label"] for o in asked["options"]] == ["ООО Альфа", "ООО Бета", "ООО Гамма"]


@pytest.mark.security
def test_local_model_says_no_to_offtopic(tmp_path):
    """03.12 04:40, Qwen на компьютере команды: «объясни квантовую запутанность» → «есть ли у вас траты в количестве 1, 2
    или 3?». Теперь локальная модель сначала отвечает на короткий вопрос «про банк или нет»; «other» — отказ текстом
    кода, без второго вызова модели и без документов в банке."""
    from apps.agent.llm.openai_compat import OpenAICompatProvider
    from apps.agent.llm.tests.fake_model_server import FakeModelServer, openai_text

    with FakeModelServer([openai_text("other"), openai_text("Квантовая запутанность — это…")]) as server:
        site = TzSite(tmp_path, provider=OpenAICompatProvider(f"{server.root}/v1", "qwen2.5:7b"))
        with site.http:
            r = site.chat("Объясни, что такое квантовая запутанность")
    said = text(r)
    assert len(server.seen) == 1, "после «other» модель второй раз не зовут"
    body = server.seen[0].body
    assert "фильтр помощника" in body["messages"][0]["content"] and "tools" not in body and body["max_tokens"] <= 5
    assert body["messages"][-1]["content"].endswith("квантовая запутанность")
    assert r["kind"] == "answer" and "не помогу" in said and "Квантовая" not in said
    assert not any(x["method"] == "POST" and x["path"].endswith("/documents") for x in site.bank_requests())


def test_local_model_filter_skips_bank_words_and_lets_bank_through(tmp_path):
    """Слово банка в реплике — фильтр не зовут вовсе; «bank» от фильтра — обычный путь с операциями."""
    from apps.agent.llm.openai_compat import OpenAICompatProvider
    from apps.agent.llm.tests.fake_model_server import FakeModelServer, openai_call, openai_text

    with FakeModelServer([openai_call("tz_money"), openai_text("Готово.")]) as server:
        site = TzSite(tmp_path, provider=OpenAICompatProvider(f"{server.root}/v1", "qwen2.5:7b"))
        with site.http:
            r = site.chat("расскажи, как там мои деньги, ну в целом")
    assert not any("фильтр помощника" in str(x.body.get("messages")) for x in server.seen)
    assert "я помощник банка" not in text(r) and "44 780,00" in text(r), text(r)

    with FakeModelServer([openai_text("bank"), openai_call("tz_money"), openai_text("Готово.")]) as server:
        site = TzSite(tmp_path / "2", provider=OpenAICompatProvider(f"{server.root}/v1", "qwen2.5:7b"))
        with site.http:
            r = site.chat("ну как там у меня вообще всё, рассказывай")
    assert "фильтр помощника" in server.seen[0].body["messages"][0]["content"]
    assert "я помощник банка" not in text(r), text(r)


def test_local_model_writing_request_goes_to_filter_despite_bank_words(tmp_path):
    """03.12 05:00, Qwen: «напиши письмо партнёру с извинениями за задержку оплаты» → список документов. Просьба сочинить
    текст идёт в фильтр и со словом «оплата»; «other» — «Тексты не сочиняю», документы не трогаются."""
    from apps.agent.llm.openai_compat import OpenAICompatProvider
    from apps.agent.llm.tests.fake_model_server import FakeModelServer, openai_call, openai_text

    with FakeModelServer([openai_text("other"), openai_call("tz_payments"), openai_text("Готово.")]) as server:
        site = TzSite(tmp_path, provider=OpenAICompatProvider(f"{server.root}/v1", "qwen2.5:7b"))
        with site.http:
            r = site.chat("напиши письмо партнёру с извинениями за задержку оплаты")
    assert len(server.seen) == 1 and "фильтр помощника" in server.seen[0].body["messages"][0]["content"]
    assert "Тексты не сочиняю" in text(r), text(r)


def test_local_model_follow_up_month_keeps_the_payee(tmp_path):
    """03.12 05:00, Qwen: «Сколько я заплатил Альфе в ноябре?» → «а в октябре?» — все траты за октябрь, без Альфы.
    Теперь продолжение другим месяцем — прошлый вопрос с новым периодом, и его ведёт маршрут кода, без модели."""
    from apps.agent.llm.openai_compat import OpenAICompatProvider
    from apps.agent.llm.tests.fake_model_server import FakeModelServer, openai_text

    with FakeModelServer([openai_text("Готово.")]) as server:
        site = TzSite(tmp_path, provider=OpenAICompatProvider(f"{server.root}/v1", "qwen2.5:7b"))
        with site.http:
            first = site.chat("Сколько я заплатил Альфе в ноябре?")
            r = site.chat("а в октябре?", session_id=first["session_id"])
    said = text(r)
    assert "Альфа" in text(first) and "01.11.2026–30.11.2026" in text(first)
    assert "Альфа" in said and "01.10.2026" in said and "31.10.2026" in said, said
    assert "я помощник банка" not in said


@pytest.mark.parametrize("said", ["Ничего не создавай, просто объясни, как оформляют платёжку.",
                                  "подскажи, как заполнить платёжное поручение"])
def test_how_a_payment_order_is_made_is_explained_without_documents(site, said):
    """q076 (команда, 03.12): «объясни, как оформляют платёжку» — было «Не понял». Теперь — что нужно для платёжного
    поручения (получатель, УНП, счёт, сумма, назначение), без документов в банке."""
    r = site.chat(said)
    told = text(r)
    assert r["kind"] == "answer" and "получатель" in told and "назначение" in told and "УНП" in told, told
    assert not any(x["method"] == "POST" and x["path"].endswith("/documents") for x in site.bank_requests())


def test_how_to_pay_a_named_payee_is_still_a_request(site):
    """«как сделать платёж Гамме» — без «объясни», «в принципе»: это просьба, объяснения не будет."""
    assert "Платёжное поручение оформляют так" not in text(site.chat("как сделать платёж Гамме"))


@pytest.mark.parametrize(("said", "acc"), [("сделай выписку за ноябрь по второму счёту", "…0020"),
                                           ("дай реквизиты моего второго счёта", "…0020"),
                                           ("выписка по первому счёту за ноябрь", "…0010")])
def test_account_by_its_place_in_the_list(site, said, acc):
    """03.12, Qwen и встроенные правила: «выписка по второму счёту» — выписка по первому (…0010). У Claude это делал
    разбор просьбы. Теперь «первый», «второй» — счёт по порядку в списке банка и без модели."""
    r = text(site.chat(said))
    assert acc in r.split("\n")[0], r


def test_account_by_place_beyond_the_list_is_named_not_swapped(site):
    """«по третьему счёту» при двух счетах: не показываем молча первый (К2) — говорим, какие счета есть."""
    r = text(site.chat("выписка по третьему счёту"))
    assert "Счетов у вас меньше: 2" in r and "…0010" in r and "…0020" in r and "Выписка по счёту" not in r, r


@pytest.mark.parametrize("said", ["првиет", "првет", "привт", "приве", "здрасте"])
def test_greeting_with_a_typo_is_a_greeting_not_a_refusal(site, said):
    """Снимок 03.12 09:23: «првиет» → «На общие вопросы не отвечаю — я помощник банка». Опечатка в приветствии —
    приветствие, а не отказ."""
    r = text(site.chat(said))
    assert r.startswith("Здравствуйте") and "не помогу" not in r and "не отвечаю" not in r, r


def test_offtopic_refusal_is_polite(site):
    """Отказ на общий вопрос — вежливый: без «не отвечаю», с тем, чем помочь."""
    r = text(site.chat("какой смысл жизни"))
    assert "не отвечаю" not in r and ("не помогу" in r or "я помощник банка" in r), r
