"""Документы в работе и прогноз (отчёт Вячеслава 02.12 11:39: К1, К5, С6, С9, сценарии 7 и 22; team150 «Статусы и очередь»,
«Условные вопросы без записи»). Каждая ошибка — фраза и перефразировки: опечатки, сленг, другой порядок слов.

Банк — свой набор данных сайта (work/tz/data-v2): на подписи черновик ООО Альфа без суммы (№ 20095233) и ООО Бета 720,00
(№ 20095232, готов к подписанию); ООО Ипсилон 3 900,00 принят банком и приостановлен (№ 20095231) — на тот же счёт
получателя, который 26.11 банк получателя отклонил с кодом AC04 «счёт закрыт» (№ 20095226)."""

# ruff: noqa: E501  — фразы и ожидания длинными строками

from __future__ import annotations

import re
from pathlib import Path

import pytest

from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
pytestmark = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    s = TzSite(tmp_path_factory.mktemp("c2track"), now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        yield s


def text_of(r: dict) -> str:
    got = "\n".join([r["summary"], *((r.get("view") or {}).get("more_text") or [])])
    return got.replace(" ", " ").replace(" ", " ")


# --- К1: «что на подписи и в обработке» — все документы с такими этапами, «нашёл N» = показано N -------------------
@pytest.mark.parametrize(
    "phrase",
    [
        "Что у меня сейчас на подписи и что висит в обработке?",
        "что на подписи и что в обработке",
        "чё висит на подписи и в обработке?",  # сленг
        "Что у меня сечас на подписи и что висит в обработке",  # опечатка
        "в обработке что висит и что на подписи",  # другой порядок
        "какие документы ждут подписи",
    ],
)
def test_k1_work_list_is_full_and_counted(site, phrase: str) -> None:
    r = site.chat(phrase)
    got = text_of(r)
    first = got.split("\n")[0]
    assert first.startswith("Документов в работе: 5") and "в обработке банка: 1" in first, got
    assert "черновик: 1" in first and "ждут вашей подписи: 1" in first, got  # черновик и готовый к подписи — разные этапы (k1b)
    for must in ("№ 20095233", "№ 20095232", "720,00 BYN", "№ 20095231", "3 900,00 BYN"):
        assert must in got, (must, got)
    assert "ждёт вашей подписи" in got and "черновик" in got  # Бета — готов к подписанию, а не «черновик»
    assert "И ещё" not in got
    shown = len(re.findall(r"^№ \d{8} от", got, re.M))
    assert shown == 5, got  # «Документов: 5» — и строк документов пять


# --- К5: «почему отклонили» — первым сам отказ: код, причина, что делать -------------------------------------------
@pytest.mark.parametrize(
    "phrase",
    [
        "Почему банк отклонил платёж ООО Ипсилон на 3 900?",
        "почему отклонили ипсилон 3900",
        "Почему банк отклонил платеж Ипсилону?",  # без ё
        "почему банк вернул платёж ООО Ипсилон",
        "почему отклонили платёж ипсилону",
        "Почему мой платёж Ипсилону отклонён",
    ],
)
def test_k5_rejection_first_with_code_and_advice(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    lines = got.split("\n")
    assert lines[0].startswith("№ 20095226 от 26.11.2026") and "ООО Ипсилон" in lines[0], got
    assert "AC04" in lines[1] and "закрыт" in lines[1] and "новый счёт" in lines[1], got
    assert "исправить реквизиты" not in lines[1]  # при закрытом счёте — узнать новый счёт, а не «исправить реквизиты»


# --- С9: платёж в обработке идёт на счёт, который уже отклоняли как закрытый --------------------------------------------
@pytest.mark.parametrize(
    "phrase",
    [
        "Что с платежом ООО Ипсилон на 3 900, который в обработке?",
        "что с платежом ипсилону который в обработке",
        "платёж Ипсилону завис в обработке, что с ним?",
        "где платёж ипсилону на 3900",
        "статус платежа ипсилону на 3 900",
        "что с моим платежом ипсилону",
    ],
)
def test_c9_warns_about_closed_account(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    assert "№ 20095231" in got and "Приостановлен банком" in got, got
    warn = next((x for x in got.split("\n") if x.startswith("Внимание:")), "")
    assert "№ 20095231" in warn and "AC04" in warn and "20095226" in warn and "новый счёт" in warn, got
    assert "…39500000" in warn


# --- сценарий 7 и С6: прогноз учитывает документы в работе и условия человека -------------------------------------------
def test_s07_forecast_counts_documents_in_work(site) -> None:
    got = text_of(site.chat("Хватит ли денег, если повторить все ноябрьские платежи?"))
    assert "Расчёт: 44 780,55 BYN − 20 386,30 BYN = 24 394,25 BYN" in got  # сам вопрос — как раньше
    assert "С документами на подписи и в обработке — ещё 4 620,00 BYN — останется 19 774,25 BYN" in got, got
    assert "№ 20095232, ООО Бета — 720,00 BYN (ждёт вашей подписи)" in got
    assert "№ 20095231, ООО Ипсилон — 3 900,00 BYN (принят банком и приостановлен)" in got
    assert "предстоящих списаний в данных банка нет" not in got  # они есть — так говорить нельзя


@pytest.mark.parametrize(
    "phrase",
    [
        "Хватит ли до конца месяца, если заплачу только аренду, налоги и взносы?",
        "хватит до конца месяца если платить тока аренду налоги и взносы",  # сленг
        "если заплачу только аренду, налоги и взносы — хватит ли денег до конца месяца?",  # другой порядок
        "Хватит ли до конца месяца, если заплачу только аренду, налоги и взносы",
        "хватит ли денег до конца месяца, если плачу только аренду, налог и взнос",
    ],
)
def test_c6_only_named_payments(site, phrase: str) -> None:
    got = text_of(site.chat(phrase))
    assert "Учёл только то, что вы назвали: аренда, налоги, взносы" in got, got
    assert "ООО Лямбда — 1 450,00 BYN" in got and "ФСЗН" in got and "ИМНС" in got
    out = next((x for x in got.split("\n") if x.startswith("Не вошли в расчёт")), "")
    assert "ООО Йота — 86,40 BYN" in out, got  # связь не называли — в расчёт не идёт
    assert "1 908,60 BYN" in got  # 1 450,00 + 243,60 + 215,00
    # документы в работе учтены все (прогноз — осторожный); ждущий подписи Бете — не из названного, сказано отдельно
    assert "ещё 4 620,00 BYN" in got
    assert "Этого нет среди названного вами (аренда, налоги, взносы), но документ уже ждёт подписи — учёл: № 20095232" in got
    assert "предстоящих списаний в данных банка нет" not in got


def test_q070_current_month_by_expected_payments(site) -> None:
    got = text_of(site.chat("Объясни, хватит ли средств на обычную аренду и связь в декабре, не готовь оплату."))
    assert "повторять нечего" not in got, got  # декабрь ещё идёт: считаем ожидаемые платежи, а не «повтор декабря»
    assert "Учёл только то, что вы назвали: аренда, связь" in got
    assert "05.12 — ООО Лямбда — 1 450,00 BYN" in got and "10.12 — ООО Йота — 86,40 BYN" in got


def test_k3_forecast_without_balances_has_no_numbers(tmp_path) -> None:
    s = TzSite(tmp_path, now="2026-12-02T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with s.http:
        s.fault("balance", "empty")
        r = s.chat("Хватит ли денег до конца месяца?")
    got = text_of(r)
    assert "сказать не могу" in got, got
    assert not re.search(r"\d[\d ]*,\d\d", got), got  # ни одной суммы: остатков банк не отдал
    view = r.get("view") or {}
    assert not view.get("headline_fact_id") and not view.get("total_fact_id"), view
