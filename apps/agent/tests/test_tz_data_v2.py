"""Свой набор данных банка из ТЗ (`work/tz/data-v2`, раздел 10 разбора ТЗ): приёмка, пересчитанная на новый набор.

Набор собирает `scripts/tz_make_data.py`; числа приёмки он же пишет в `work/tz/data-v2/README.md`. Здесь проверяется,
что набор цел (совпадает со скриптом, реквизиты с верными разрядами, исправлено обещанное) и что помощник на нём даёт
те же ответы, что записаны в приёмке. Набора на диске нет — тесты пропускаются.
"""

# ruff: noqa: E501  — длинные строки: фразы и ответы

from __future__ import annotations

import importlib.util
import json

import pytest

from apps.agent.tests.tz_site import TzSite
from apps.common.requisites_check import iban_checksum_ok, unp_checksum_ok
from apps.common.settings import ROOT, TZ_DATA_ORIGINAL, TZ_DATA_OWN, load_settings

DATA = ROOT / TZ_DATA_OWN
pytestmark = pytest.mark.skipif(not (DATA / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")
MAIN, POOR, EMPTY, NO_ACCOUNTS, CHEM = 2000000020, 2000000022, 2000000023, 2000000024, 2000000030


def read(name: str):  # noqa: ANN201
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def text(r: dict) -> str:
    return r["summary"].replace("\xa0", " ")


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> TzSite:
    s = TzSite(tmp_path_factory.mktemp("tz_v2"), HW_TZ_DATA_DIR=TZ_DATA_OWN)
    with s.http:
        yield s


def drop(site: TzSite, r: dict, client_id: int = MAIN) -> None:
    """Убрать подготовленный черновик: следующая проверка начинает с чистого листа."""
    site.chat("нет", session_id=r["session_id"], client_id=client_id)
    site.chat("", session_id=r["session_id"], option_id="o2", client_id=client_id)


# --- сам набор -------------------------------------------------------------------------------------------------------
def test_files_are_exactly_what_the_script_builds():
    spec = importlib.util.spec_from_file_location("tz_make_data", ROOT / "scripts" / "tz_make_data.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    for name, value in module.build().items():
        assert (DATA / name).read_text(encoding="utf-8") == module.dump(value), f"{name} правили руками или скрипт изменился"


def test_what_was_promised_to_be_fixed():
    clients, parties = read("clients.json"), read("counterparties.json")
    owners: dict[str, int] = {}
    for c in clients:
        assert unp_checksum_ok(c["unp"]) and c["type"]["id"] and c["branch"]["bic"]
        if c["type"]["nameShort"] == "ИП":
            assert c["name"].endswith(c["contacts"]["chiefName"])  # руководитель у ИП — он сам
        for acc in c["accounts"]:
            assert iban_checksum_ok(acc) and acc not in owners  # один счёт — один клиент
            owners[acc] = c["id"]
    balances = {(b["clientId"], b["accountNumber"]) for b in read("balances.json")}
    assert balances == {(cid, acc) for acc, cid in owners.items()}  # у каждого счёта клиента есть остаток
    assert any(not b["balance"].endswith(".00") for b in read("balances.json"))  # остатки с копейками
    ids = [p["counterparty_id"] for p in parties]
    assert len(ids) == len(set(ids))  # номера контрагентов не повторяются
    assert {"ООО Тета", "ООО Сигма"} <= {p["name"] for p in parties}
    assert all(unp_checksum_ok(p["unp"]) and iban_checksum_ok(p["account"]) and p["bic"] for p in parties)
    by_unp: dict[str, set[str]] = {}
    for p in parties:
        by_unp.setdefault(p["unp"], set()).add(p["account"])
    for path in DATA.glob("documents_*.json"):
        cid = int(path.stem.split("_")[1])
        mine = {acc for acc, owner in owners.items() if owner == cid}
        for doc in json.loads(path.read_text(encoding="utf-8")):
            a = {x["enumName"]: x["value"] for x in doc["attributes"]}
            if a["COMMON_COLUMNS_CONTRAGENT_ACCOUNT"] in mine:  # поступление: платит контрагент из справочника
                assert a["COMMON_COLUMNS_CUSTOMER_ACCOUNT"] in by_unp[a["COMMON_COLUMNS_CUSTOMER_UNP"]]
                continue
            assert a["COMMON_COLUMNS_CUSTOMER_ACCOUNT"] in mine
            # счёт получателя в документе — один из его счетов в справочнике
            assert a["COMMON_COLUMNS_CONTRAGENT_ACCOUNT"] in by_unp[a["COMMON_COLUMNS_CONTRAGENT_IDENTIFICATION_NUMBER"]]
    real = "СБЕР"
    assert real not in json.dumps([clients, parties], ensure_ascii=False)  # названия банков выдуманы


def test_which_set_is_used_by_default(monkeypatch):
    """Не задано — на показе свой набор, в тестах — файлы организаторов; заданное явно — главнее."""
    assert load_settings().tz_data_dir == ROOT / TZ_DATA_ORIGINAL
    monkeypatch.setenv("HW_TESTING", "0")
    assert load_settings().tz_data_dir == ROOT / TZ_DATA_OWN
    assert load_settings(HW_TZ_DATA_DIR=TZ_DATA_ORIGINAL).tz_data_dir == ROOT / TZ_DATA_ORIGINAL


def test_bank_checks_iban_digits_on_the_own_set(site):
    """В своём наборе все счета верные — и банк проверяет контрольные разряды: неверный счёт — 422 с понятным текстом."""
    assert site.bank.strict_iban is True
    head = {**site.head(), "X-Request-ID": "6f1c1c1e-0b6a-4b7e-9d43-2c1a3a1a9a21", "X-Idempotency-Key": "6f1c1c1e-0b6a-4b7e-9d43-2c1a3a1a9a22"}
    made = site.bank_http.post(f"/api/v1/clients/{MAIN}/documents", headers=head,
                               json={"docType": "PAYDOCBY", "serviceType": "MOBILE_CLIENT", "customerCreatorId": site.login()["userId"]})  # fmt: skip
    assert made.status_code == 201, made.text
    wrong = "BY00UCHB30121962750139330000"
    bad = site.bank_http.patch(f"/api/v1/clients/{MAIN}/documents/{made.json()['id']}", headers=head,
                               json={"attributes": [{"enumName": "COMMON_COLUMNS_CONTRAGENT_ACCOUNT", "value": wrong}]})  # fmt: skip
    assert bad.status_code == 422 and "контрольные разряды" in bad.json()["message"]


# --- приёмка: числа из work/tz/data-v2/README.md ---------------------------------------------------------------------
def test_money(site):
    r = site.chat("Сколько у меня денег?")
    assert "24 950,35" in text(r) and "19 830,20" in text(r) and "Всего: 44 780,55 BYN" in text(r)
    assert "запросов: 2" in text(r)


def test_search_by_counterparty(site):
    r = site.chat("Найди последний платёж Альфе")
    assert text(r).startswith("Последний платёж ООО Альфа: № 20095193 от 12.11.2026, 840,50 BYN")
    assert "Доплата по договору № 12 от 02.11.2026 за товары" in text(r)
    r = site.chat("Сколько я заплатил Гамме в ноябре?")
    assert "10 950,80 BYN, платежей — 2" in text(r) and "4 200,00" in text(r) and "6 750,80" in text(r)


def test_repeat_is_a_draft_with_full_requisites(site):
    r = site.chat("Повтори последний платёж Бете")
    assert r["kind"] == "confirmation_required" and text(r).startswith("Черновик платежа подготовлен. Подтвердите отправку.")
    assert "1 950,00 BYN" in text(r) and "Аванс по договору № 45 от 05.11.2026 за услуги" in text(r)
    assert "Счёт списания — …0020" in text(r) and "UCHBBY2X" in text(r)
    drop(site, r)


def test_forecast_november_and_income_is_named(site):
    r = site.chat("Хватит ли денег, если повторить все ноябрьские платежи?")
    assert "платежи за 01.11.2026–30.11.2026 — 20 386,30 BYN (платежей: 10); останется 24 394,25 BYN" in text(r)
    assert "Расчёт: 44 780,55 BYN − 20 386,30 BYN = 24 394,25 BYN" in text(r)
    # поступления в данных есть: названы числом и не выданы за будущие деньги
    assert "Поступления за 01.09.2026–30.11.2026: 6 на 28 901,25 BYN, в среднем 9 633,75 BYN в месяц" in text(r)
    assert "В расчёт не входят" in text(r)
    assert any("когда и сколько поступит" in a["text"] for a in r["assumptions"])


def test_forecast_till_the_end_of_month_by_monthly_payments(site):
    """«Хватит ли до конца месяца?» — не по среднему, а по ежемесячным платежам: кому, когда и сколько."""
    for phrase in ("хватит ли денег до конца месяца", "Хватит ли денег на регулярные платежи?"):
        r = site.chat(phrase)
        assert "ежемесячные платежи до конца декабря — 1 995,00 BYN (платежей: 4); останется 42 785,55 BYN" in text(r), text(r)
        for line in ("05.12 — ООО Лямбда — 1 450,00 BYN", "10.12 — ООО Йота — 86,40 BYN",
                     "15.12 — ФСЗН Ленинского района г. Минска — 243,60 BYN",
                     "28.12 — ИМНС по Ленинскому району г. Минска — 215,00 BYN"):  # fmt: skip
            assert line in text(r), (line, text(r))
        assert "ООО Гамма" not in text(r)  # поставщик с разными суммами — не ежемесячный платёж
        assert any("уйдут в те же числа" in a["text"] for a in r["assumptions"])
    why = site.chat("почему ты так решил?", session_id=r["session_id"])
    assert "Что я получил из банка" in text(why) and "Что предположил и чего не знаю" in text(why)


def test_ambiguity_empty_and_wrong_requests(site):
    r = site.chat("Повтори платёж Гамме")  # у контрагента два счёта в справочнике
    assert r["kind"] == "clarification" and len(r["options"]) == 2 and "несколько счетов" in text(r)
    r = site.chat("Найди платежи Омеге")
    assert r["kind"] == "clarification" and "нет ни в справочнике банка" in text(r) and "ООО Альфа" in str(r["options"])
    r = site.chat("Заплати Альфе -500")
    assert "Сумма должна быть больше нуля" in text(r)
    r = site.chat("переведи денег")
    assert r["kind"] == "clarification" and text(r).startswith("Укажите сумму и получателя")


def test_other_clients(site):
    r = site.chat("Повтори платёж Дзете", client_id=POOR)
    assert "На счёте …0012 18,40 BYN, платёж — 920,40 BYN: не хватает 902,00 BYN" in text(r)
    assert "расхождение" not in text(r).lower()  # в своём наборе счёт платежа — счёт клиента
    r = site.chat("Покажи мои платежи", client_id=EMPTY)
    assert "история пуста" in text(r) and "11 040,75" in text(r)
    r = site.chat("Сколько у меня денег?", client_id=NO_ACCOUNTS)
    assert "Счетов у вас нет" in text(r)
    r = site.chat("Заплати Астре 1000 за реактивы", client_id=CHEM)
    assert r["kind"] == "clarification" and len(r["options"]) == 2


def test_incoming_payments_are_not_the_clients_documents(site):
    """Поступление — строка выписки, а не документ клиента: в платежи, получатели и счета клиента оно не попадает."""
    r = site.chat("Покажи мои платежи")
    assert text(r).startswith("Ваши платежи: 24 на 34 306,30 BYN")
    r = site.chat("Сколько у меня денег?")
    assert "не числится" not in text(r) and "запросов: 2" in text(r)  # счета плательщиков не стали «счетами клиента»
    r = site.chat("покажи поступления за ноябрь")
    assert "поступило 10 670,75 BYN" in text(r)


# --- вторая презентация (раздел 11 разбора): путь документа -----------------------------------------------------------
def test_where_is_my_payment(site):
    """«Где мой платёж?»: по каждому документу в работе — этап, что он значит и что делать. Приём — не исполнение,
    отказ с кодом причины — деньги не двигались, «исполнен» у плательщика — ещё не «зачислено» у получателя."""
    r = site.chat("Где мой платёж?")
    said = text(r)
    assert "№ 20095233" in said and "Этап: черновик" in said
    assert "№ 20095232" in said and "Этап: ждёт вашей подписи" in said
    assert "№ 20095231" in said and "принят банком 01.12.2026, но не исполнен. Приостановлен банком" in said
    assert "Источник — документы банка" in said
    r = site.chat("где мой платёж Ипсилону?")  # приостановленный и отклонённый — оба объяснены
    said = text(r)
    assert "№ 20095231" in said and "№ 20095226" in said and "Код причины AC04: счёт получателя закрыт" in said
    assert "деньги не двигались" in said and "№ 20095233" not in said
    r = site.chat("что с платежом 20095185")
    assert "Код причины AM05" in text(r) and "Этап: отклонён" in text(r)
    r = site.chat("дошли ли деньги Бете?")
    said = text(r)
    assert "№ 20095195" in said and "Этап: исполнен 16.11.2026" in said and "ещё не «зачислено» у получателя" in said
    assert "референс IFT0000020095195" in said
    r = site.chat("какой статус у документа 99999999")
    assert "Документа № 99999999 среди ваших документов нет" in text(r)
    why = site.chat("почему ты так решил?", session_id=r["session_id"])
    assert "Что я получил из банка" in text(why)


def test_rejected_and_held_documents_do_not_count_as_payments(site):
    """Отклонённый и приостановленный документы — не платежи: в «последний платёж» и в суммы они не входят."""
    r = site.chat("Сколько я заплатил Йоте в ноябре?")
    assert "86,40 BYN, платежей — 1" in text(r)  # отклонённый дубликат № 20095185 не посчитан
    r = site.chat("Найди последний платёж Ипсилону")
    assert "20095226" not in text(r).split("\n")[0] and "20095231" not in text(r).split("\n")[0]


def test_payment_as_iso20022_message(site):
    """«Скачать в ISO 20022» в карточке документа банка из ТЗ: то же сообщение pain.001, что у наших банков, проходит
    ту же схему; чужой документ и документ без реквизитов не выгружаются."""
    from apps.common.iso20022 import pain001

    r = site.http.get("/v1/documents/20095193/iso20022", headers=site.head())
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    assert 'filename="pain001-20095193.xml"' in r.headers["content-disposition"]
    assert pain001.validate(r.content) == []
    xml = r.content.decode("utf-8")
    assert "840.50" in xml and "ООО Альфа" in xml and "UCHBBY2X" in xml
    assert site.http.get("/v1/documents/20095193/iso20022", headers=site.head(POOR)).status_code == 404
    assert site.http.get("/v1/documents/20095233/iso20022", headers=site.head()).status_code == 404  # черновик без суммы
    assert site.http.get("/v1/documents/20095193/iso20022").status_code == 401
