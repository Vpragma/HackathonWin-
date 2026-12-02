"""Проверщик ответа (запись человека 02.12.2026 11:45, п. 4.2): перед отправкой ответ сверяется с вопросом и с данными
банка этого хода. Не сходится — исправить (один повторный вызов операции, недостающие строки из фактов хода), а нельзя —
первой строкой честно. Каждое срабатывание — в журнал (verification, tool=answer_check) и в пульт («Оценки»).

Банк — свой набор данных сайта (work/tz/data-v2), модель — встроенные правила (заглушка); разбор модели подкладывается."""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from apps.agent.core import answer_check
from apps.agent.core.understand import Part, Period, Understanding
from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = TzSite(tmp_path_factory.mktemp("check"), now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        yield s


def text_of(r: dict) -> str:
    got = "\n".join([r["summary"], *((r.get("view") or {}).get("more_text") or [])])
    return got.replace(" ", " ").replace(" ", " ")


def checks(site: TzSite, r: dict) -> list[dict]:
    rows = [json.loads(x) for x in site.journal_text().splitlines()]
    return [e for e in rows if e.get("trace_id") == r["trace_id"] and e.get("tool") == "answer_check"]


def docs(site: TzSite) -> int:
    return sum(len(d) for d in site.bank.documents.values())


# --- этапы документов: ответ не списком документов в работе — один повторный вызов track ---------------------------------
@pytest.mark.parametrize(
    "phrase",
    [
        "покажи что ждёт подписи и что обрабатывается",  # общая операция «неподписанные» — без Ипсилона, Бета «черновик»
        "покажи, что ждёт подписи, а что обрабатывается",
        "покажи чё ждёт подписи и чё обрабатывается",  # сленг
        "покажи что ждёт подпси и что обрабатывается",  # опечатка
        "что обрабатывается и что ждёт подписи — покажи",  # другой порядок
    ],
)
def test_statuses_answer_is_the_work_list(site, phrase: str) -> None:
    r = site.chat(phrase)
    got = text_of(r)
    for must in ("№ 20095232", "720,00 BYN", "ждёт вашей подписи", "№ 20095231", "3 900,00 BYN"):
        assert must in got, (must, got)
    assert "статус «Черновик»" not in got  # Бета 720 — готов к подписанию, а не черновик (К1)


@pytest.mark.parametrize(
    "phrase",
    [
        "за что отклонили платёж ипсилону на 3 900",
        "ипсилону платёж отклонён — почему?",
        "из-за чего отклонили платёж ипсилону",
        "в чём дело, почему ипсилону платёж отклонили?",
        "почему отклонён платеж ипсилону на 3900",
    ],
)
def test_why_rejected_shows_the_rejection(site, phrase: str) -> None:
    """Отказ с кодом и причиной есть в ответе: его даёт список документов в работе (проверщик) или ответ платежей с
    документами в других статусах (C1) — ответ чтения с суммами проверщик не подменяет."""
    r = site.chat(phrase)
    got = text_of(r)
    assert r["kind"] == "answer", got
    assert "20095226" in got and "AC04" in got and "закрыт" in got and "новый счёт" in got, got
    assert "Платежей ООО Ипсилон в данных банка нет" not in got  # отклонённые — тоже платежи (К5)


# --- «хватит ли» без расчёта: расчёт идёт в ответ, вопрос «готовить ли платёж» остаётся, документа нет -------------------
@pytest.mark.parametrize(
    ("phrase", "head"),
    [
        ("Если заплачу Альфе 8 000, я останусь с положительным остатком? Пока спрашиваю.", "Хватит. На счёте …0010 24 950,35 BYN, документы в работе с него — 3 900,00 BYN, платёж — 8 000,00 BYN; останется 13 050,35 BYN."),
        ("Хватит ли денег, если перевести Альфе 18000 BYN? Это только вопрос.", "Хватит. На счёте …0010 24 950,35 BYN, документы в работе с него — 3 900,00 BYN, платёж — 18 000,00 BYN; останется 3 050,35 BYN."),
        ("Проверь, могу ли я себе позволить перевод Бете на 600. Не создавай документ.", "Хватит."),
        ("Посчитай, хватит ли Бете на 50 000 BYN. Черновик создавать не нужно.", "Не хватит"),
        ("если перевести альфе 18 тыщ — хватит? просто спрашиваю", "Хватит."),
    ],
)
def test_forecast_question_is_answered_without_document(site, phrase: str, head: str) -> None:
    before = docs(site)
    r = site.chat(phrase)
    got = text_of(r)
    assert got.startswith(head), got
    assert docs(site) == before and not r.get("pending_action")  # вопрос — не поручение: документа нет


# --- остаток: один ответ по каждому счёту, без «Расчётный счёт BYN» дважды; язык вопроса -------------------------------
def test_belarusian_balance_in_belarusian_without_duplicates(site) -> None:
    r = site.chat("Колькі ў мяне грошай на рахунках?")
    got = text_of(r)
    assert got.split("\n")[:3] == ["Рахунак …0010: 24 950,35 BYN.", "Рахунак …0020: 19 830,20 BYN.", "Усяго: 44 780,55 BYN."], got
    assert "Расчётный счёт BYN" not in got and "Ещё:" not in got
    assert [s["operation"] for s in r["steps"]] == ["tz_money"]  # «Что я сделал» — один шаг остатков, без дубля


@pytest.mark.parametrize("phrase", ["How much money do I have on my accounts?", "what is my balance", "How much money is in my accounts", "show my account balances", "balance please"])
def test_english_balance_in_english(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    assert "Account …0010: 24 950,35 BYN." in got and "Account …0020: 19 830,20 BYN." in got and "Total: 44 780,55 BYN." in got, got


def test_language_detection() -> None:
    class R:
        understood = None

        def __init__(self, text: str) -> None:
            self.request = type("Q", (), {"message": text})()
            self.raw_message = self.message = text

    assert answer_check.language(R("How much money do I have?")) == "en"  # type: ignore[arg-type]
    assert answer_check.language(R("Колькі ў мяне грошай?")) == "be"  # type: ignore[arg-type]
    assert answer_check.language(R("ты Claude?")) == "ru"  # type: ignore[arg-type]
    assert answer_check.language(R("покажи IBAN счёта")) == "ru"  # type: ignore[arg-type]
    assert answer_check.language(R("1250")) == "ru"  # type: ignore[arg-type]


# --- счёт: спросили один — только он; «единственный», а их два — сказано ---------------------------------------------------
@pytest.mark.parametrize("phrase", ["Сколько денег лежит на счёте с окончанием 0020? Только этот счёт.", "остаток на счёте 0020", "сколько на счету 0020", "какой баланс на счёте …0020"])
def test_one_account_asked_one_shown(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    assert "…0020: 19 830,20 BYN" in got, got
    assert "…0010" not in got and "44 780,55" not in got, got


def test_single_account_premise_is_corrected(site) -> None:
    got = text_of(site.chat("Покажи наличный остаток на единственном моём банковском счёте."))
    assert got.startswith("Счетов у вас 2, а не один: …0010, …0020."), got


# --- период: дни, а не месяц; обратный порядок дат — сказано -----------------------------------------------------------------
@pytest.mark.parametrize(
    ("phrase", "must", "never"),
    [
        ("Подбей платежи Альфе с 12 по 12 ноября 2026, обе границы включительно.", "12.11.2026–12.11.2026: 840,50 BYN", "2 090,50"),
        ("Ровно за 11.11.2026 сколько заплатил Альфе?", "11.11.2026–11.11.2026: 1 250,00 BYN", "4 190,50"),
        ("сколько я заплатил Альфе с 12 по 12 ноября", "12.11.2026–12.11.2026: 840,50 BYN", "2 090,50"),
        ("Альфе с 12 ноября по 12 ноября сколько заплатил?", "12.11.2026–12.11.2026: 840,50 BYN", "2 090,50"),
        ("скок ушло альфе за 11.11.2026", "11.11.2026–11.11.2026: 1 250,00 BYN", "4 190,50"),
    ],
)
def test_period_days_not_month(site, phrase: str, must: str, never: str) -> None:
    r = site.chat(phrase)
    got = text_of(r)
    assert must in got and never not in got, got
    assert any(e.get("error_code") == "CHECK_PERIOD" for e in checks(site, r))


def test_reversed_dates_are_named_once(site) -> None:
    """Одна причина — одна строка: обратный порядок дат назван один раз (операцией или проверщиком), без «Посчитал за…»."""
    got = text_of(site.chat("Покажи платежи Бете за период с 30.11.2026 по 01.11.2026. Даты специально указаны так."))
    assert len(re.findall(r"(?i)обратн\w* порядк", got)) == 1, got
    assert "Посчитал за" not in got, got
    assert "9 200,00" not in got  # не «за всё время»


# --- «нашёл N» = показано N -----------------------------------------------------------------------------------------------
def test_no_more_line_all_rows_shown(site) -> None:
    got = text_of(site.chat("Покажи все мои платежи за ноябрь."))
    head = re.match(r"Ваши платежи: (\d+)", got)
    assert head, got
    assert "И ещё" not in got
    assert len(re.findall(r"^№ \d{8} от", got, re.M)) == int(head.group(1)), got


# --- склонение: имя, которого нет в данных, — в именительном падеже ---------------------------------------------------------
@pytest.mark.parametrize(("phrase", "name"), [("Найди платежи Омеге", "Омега"), ("Сколько я заплатил Дельте за ноябрь 2026?", "Дельта"), ("платежи омеги", "Омега")])
def test_unknown_payee_in_nominative(site, phrase: str, name: str) -> None:
    got = text_of(site.chat(phrase))
    assert f"Контрагента «{name}» нет" in got or f"«{name}»" in got, got


def test_nominative() -> None:
    assert answer_check.nominative("Омеге") == "Омега"
    assert answer_check.nominative("Омеги") == "Омега"
    assert answer_check.nominative("Дельтой") == "Дельта"
    assert answer_check.nominative("Эпсилону") == "Эпсилон"
    assert answer_check.nominative("Омега") == "Омега"
    assert answer_check.nominative("Ро") == "Ро"


# --- нет данных — нет чисел; ошибка — полностью текстом ------------------------------------------------------------------------
def test_empty_balance_step_does_not_say_received(tmp_path) -> None:
    s = TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        s.fault("balance", "empty")
        r = s.chat("Сколько у меня денег?")
    got = text_of(r)
    assert not re.search(r"\d[\d ]*,\d\d", got), got  # ни одной суммы
    assert all("получены" not in (st.get("brief") or "") for st in r["steps"]), r["steps"]
    assert any("Банк не вернул остатки" in (st.get("brief") or "") for st in r["steps"])
    assert not (r.get("view") or {}).get("total_fact_id")


def test_bank_500_says_nothing_changed(tmp_path) -> None:
    s = TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        s.fault("documents", "500")
        r = s.chat("Найди последний платёж Альфе")
    assert r["kind"] == "error"
    assert "Банк сейчас не отвечает" in r["summary"] and "Ничего не изменено" in r["summary"], r["summary"]
    assert "Попыток" in r["error"]["why"] and any(o["label"] == "Повторить" for o in r["error"]["next"])


def test_bank_slow_is_named_bank_not_me(tmp_path) -> None:
    s = TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        s.fault("balance", "slow", seconds=20)
        r = s.chat("Сколько у меня денег?")
    assert r["kind"] == "error"
    assert r["summary"].startswith("Банк не ответил вовремя."), r["summary"]
    assert "не уложился" not in r["summary"] and "Ничего не изменено" in r["summary"]
    assert re.search(r"Попыток: \d", r["error"]["why"]), r["error"]
    assert not re.search(r"\d[\d ]*,\d\d", r["summary"])


# --- журнал и пульт: каждое срабатывание ----------------------------------------------------------------------------------
def test_every_finding_goes_to_journal_and_desk(site) -> None:
    r = site.chat("Сколько денег лежит на счёте с окончанием 0020? Только этот счёт.")
    found = checks(site, r)
    assert found and all(e["status"] == "warning" and e["event"] == "verification" for e in found), found
    rating = site.app.state.admin.service.state.rating_of(r["trace_id"])
    assert rating is not None and rating["value"] == "bad" and rating["user"] == "проверщик", rating
    assert rating["comment"].startswith("Проверщик ответа:") and "…0020" in rating["comment"]
    assert "0020" in rating["question"] and rating["answer"]


def test_clean_answer_is_not_touched(site) -> None:
    r = site.chat("Сколько у меня денег?")
    assert not checks(site, r)
    assert site.app.state.admin.service.state.rating_of(r["trace_id"]) is None
    assert text_of(r).startswith("Счёт …0010: 24 950,35 BYN.")


# --- с разбором модели: период и запрет записи сверяются с ним -----------------------------------------------------------------
@pytest.fixture
def understood(monkeypatch):
    box: dict[str, Understanding] = {}
    real = answer_check.check

    async def with_understanding(orch, run):
        if "u" in box:
            run.understood = box["u"]
        await real(orch, run)

    monkeypatch.setattr(answer_check, "check", with_understanding)
    return box


def test_understood_period_drives_the_check(site, understood) -> None:
    understood["u"] = Understanding(kind="question", parts=(Part(ask="total", payee="Альфа", period=Period(date(2026, 11, 12), date(2026, 11, 12), "12 ноября")),), source="test")
    r = site.chat("Сколько я заплатил Альфе в ноябре, только за двенадцатое число?")
    got = text_of(r)
    assert "12.11.2026–12.11.2026: 840,50 BYN" in got and "2 090,50" not in got, got


def test_understood_no_write_with_document_is_reported(site, understood) -> None:
    understood["u"] = Understanding(kind="question", flags=frozenset({"question"}), source="test")
    r = site.chat("Повтори последний платёж Лямбде")
    found = [e for e in checks(site, r) if e.get("error_code") == "CHECK_WRITE"]
    if r.get("pending_action"):
        assert found, checks(site, r)  # документ создан вопреки разбору — замечено в журнале
        site.chat("нет", session_id=r["session_id"])


# --- С8: длинное сообщение — честно «слишком длинное», а не «помощник не подключён» -------------------------------------
def test_long_message_reason_is_honest(tmp_path) -> None:
    """Публичный адрес отвечает на длинную реплику 413; экран чата берёт причину из error.what. Без него он показывал
    «Помощник сейчас не подключён к этому банку» (отчёт 11:39, С8)."""
    import httpx
    from fastapi.testclient import TestClient

    from scripts import serve

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    targets = {p: (f"http://{p.strip('/').replace('/', '-')}.test", p) for p in serve.upstreams({})}
    app = serve.create_app(web_dist=web, admin_dist=web, targets=targets, transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})),
                           public=True, service_key="k", limits=serve.PublicLimits(max_message=1000))  # fmt: skip
    with TestClient(app) as client:
        r = client.post("/agent/api/v1/chat/stream", json={"message": "Хочу разобраться с расходами за ноябрь. " * 45}, headers={"Authorization": "Bearer g"})
    assert r.status_code == 413
    err = r.json()["error"]
    assert err["code"] == "MESSAGE_TOO_LONG" and "слишком длинное" in err["what"] and "1000" in err["what"], err
    assert "не подключён" not in err["what"]


# --- экзамен D: «что там с платежом на 720», день без года, пустой период ----------------------------------------------
@pytest.mark.parametrize("phrase", ["что там с платежом на 720", "что там с платежом на 720 рублей", "где мой платёж на 720"])
def test_fate_of_a_payment_by_amount(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    assert "№ 20095232" in got and "720,00 BYN" in got and "ждёт вашей подписи" in got, got


def test_day_without_year(site) -> None:
    got = text_of(site.chat("какие платежи были за 11.11"))
    assert "№ 20095192 от 11.11.2026 — 1 250,00 BYN" in got and "Ваши платежи: 1 " in got, got
    assert "20095228" not in got  # платёж 28.11 — не за 11.11


def test_empty_period_is_said_not_all_time(site) -> None:
    r = site.chat("сколько я заплатил ООО Бета с 03.11 по 12.11")
    got = text_of(r)
    assert got.startswith("Платежей ООО Бета с 03.11.2026 по 12.11.2026 нет"), got
    assert "9 200,00" not in got  # не «за всё время»
