"""Банк из ТЗ: живые формулировки жюри доходят до нужной операции без модели (встроенные правила и маршрут фраз).

Жюри пишет своими словами, а внешней модели у этого банка нет — поэтому набор фраз здесь и есть проверка «приёма запроса».
Нет файлов организаторов (`work/tz/data`) — тесты пропускаются.
"""

# ruff: noqa: E501  — длинные строки: фразы

from __future__ import annotations

import pytest

from apps.agent.tests.tz_site import HAVE_DATA, NO_DATA, TzSite

pytestmark = pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)

MONEY = [
    "Сколько у меня денег?", "какой у меня остаток", "покажи баланс", "остатки по счетам", "что на счетах?",
    "сколько средств на счёте", "сколько всего денег на счетах", "Баланс", "остаток", "что по деньгам?",
    "деньги на счету есть?",
]  # fmt: skip
LATEST = [
    "Найди последний платёж Альфе", "когда я последний раз платил Бете", "покажи последнюю оплату Гамме",
    "последний платеж альфе", "какой был последний платёж бете?", "найди мой последний платёж ООО Альфа",
]  # fmt: skip
LISTED = [
    "Покажи платежи Альфе", "какие платежи были Гамме в ноябре", "история платежей Бете", "все платежи бете",
    "найди операции по Гамме", "платежи альфе",
]  # fmt: skip
TOTAL = [
    "Сколько я заплатил Гамме в ноябре?", "сколько всего ушло Альфе", "на какую сумму я платил Бете",
    "сколько перевёл гамме", "сколько мы заплатили бете за ноябрь",
]  # fmt: skip
REPEAT = [
    "Повтори последний платёж Бете", "повтори платёж альфе", "продублируй оплату Бете", "сделай такой же платёж Альфе",
    "оплати Бете как в прошлый раз", "ещё раз заплати Альфе", "повтори бете", "сделай всё как в прошлый раз для альфы",
    "мне надо рассчитаться с бетой как обычно",
]  # fmt: skip
FORECAST = [
    "Хватит ли денег, если повторить все ноябрьские платежи?", "хватит ли мне денег на регулярные платежи",
    "хватит ли денег до конца месяца", "сколько останется после регулярных платежей", "прогноз остатка",
    "хватит ли денег заплатить Альфе 5000", "хватит ли на платёж Бете 30000?", "а на регулярные платежи в декабре хватит?",
]  # fmt: skip
PAY = [
    "Заплати Альфе 500 за товар", "переведи Бете 300 рублей за услуги", "оплати Альфе 1200 по договору 5",
    "отправь Альфе 200 за доставку", "создай платёжку Бете на 300 за аренду", "подготовь платёж Альфе 150 за материалы",
    "закинь бете пятьсот рублей за консультацию",
]  # fmt: skip
VAGUE = ["переведи денег", "заплати", "хочу оплатить", "нужно перевести деньги"]
WHY = ["почему ты так решил?", "объясни своё решение", "как ты это посчитал", "откуда эти цифры?", "почему такой ответ", "обоснуй"]


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> TzSite:
    s = TzSite(tmp_path_factory.mktemp("tz_phrases"))
    with s.http:
        yield s


def last_op(r: dict) -> str:
    done = [s["operation"] for s in r.get("steps") or []]
    return done[-1] if done else ""


@pytest.mark.parametrize("phrase", MONEY)
def test_money(site, phrase):
    r = site.chat(phrase)
    assert last_op(r) == "tz_money" and "44 780,00" in r["summary"].replace(" ", " "), r["summary"]


@pytest.mark.parametrize("phrase", LATEST)
def test_latest_payment(site, phrase):
    r = site.chat(phrase)
    assert last_op(r) == "tz_payments" and r["summary"].startswith("Последний платёж"), r["summary"]
    assert "Источник — документы банка" in r["summary"]


@pytest.mark.parametrize("phrase", LISTED)
def test_payments_list(site, phrase):
    r = site.chat(phrase)
    assert last_op(r) == "tz_payments" and "платежей —" in r["summary"] and "№ 2009" in r["summary"], r["summary"]


@pytest.mark.parametrize("phrase", TOTAL)
def test_paid_total(site, phrase):
    r = site.chat(phrase)
    assert last_op(r) == "tz_payments" and "платежей —" in r["summary"], r["summary"]


@pytest.mark.parametrize("phrase", REPEAT)
def test_repeat(site, phrase):
    r = site.chat(phrase)
    assert r["kind"] == "confirmation_required" and r["summary"].startswith("Черновик платежа подготовлен"), r["summary"]
    site.chat("нет", session_id=r["session_id"])
    site.chat("", session_id=r["session_id"], option_id="o2")  # черновик удалён: следующая фраза начинает с чистого листа


@pytest.mark.parametrize("phrase", FORECAST)
def test_forecast(site, phrase):
    r = site.chat(phrase)
    assert last_op(r) == "tz_forecast" and r["kind"] == "answer", (r["kind"], r["summary"])
    assert r["summary"].startswith(("Хватит", "Не хватит")), r["summary"]
    assert not r.get("pending_action")  # вопрос «хватит ли» документа не готовит


@pytest.mark.parametrize("phrase", PAY)
def test_new_payment(site, phrase):
    r = site.chat(phrase)
    assert r["kind"] == "confirmation_required" and "Счёт списания — …" in r["summary"], (r["kind"], r["summary"])
    site.chat("нет", session_id=r["session_id"])
    site.chat("", session_id=r["session_id"], option_id="o2")


@pytest.mark.parametrize("phrase", VAGUE)
def test_vague_request_is_one_question(site, phrase):
    r = site.chat(phrase)
    assert r["kind"] == "clarification" and r["summary"].startswith("Укажите сумму и получателя"), r["summary"]
    assert len(r["options"]) == 3


@pytest.mark.parametrize("phrase", WHY)
def test_why(site, phrase):
    first = site.chat("Сколько у меня денег?")
    r = site.chat(phrase, session_id=first["session_id"])
    assert r["summary"].startswith("Объясняю ответ на «Сколько у меня денег?»"), r["summary"]
    assert "Что я получил из банка:" in r["summary"]


@pytest.mark.parametrize("phrase", ["привет", "спасибо", "что ты умеешь?"])
def test_small_talk_goes_the_usual_way(site, phrase):
    r = site.chat(phrase)
    assert r["kind"] == "answer" and not r.get("steps"), r["summary"]


@pytest.mark.parametrize("phrase", ["Покажи мои платежи", "кому я платил в ноябре?"])
def test_all_payments_of_the_client(site, phrase):
    r = site.chat(phrase)
    assert last_op(r) == "tz_payments" and r["summary"].startswith("Ваши платежи: 6 на 18"), r["summary"]


BIGGEST = ["найди самый крупный платеж и покажи", "какой платёж был самым крупным?", "покажи самый большой платёж",
           "самый крупный платёж"]  # fmt: skip


@pytest.mark.parametrize("phrase", BIGGEST)
def test_biggest_payment_is_one_payment_not_the_list(site, phrase):
    """Снимок пульта 02.12 23:10: «найди самый крупный платеж и покажи» — список «Ваши платежи: 25…» по дате, крупнейшего
    в нём не было. Ответ — один платёж, крупнейший из платежей клиента (6 750,80 Гамме из шести)."""
    r = site.chat(phrase)
    text = r["summary"].replace(" ", " ")
    assert last_op(r) == "search_transactions" and text.startswith("Самая крупная трата"), text
    assert "6 750,80 BYN, ООО Гамма" in text and "Ваши платежи" not in text


def test_biggest_smallest_and_top_payments_keep_payee_and_period(site):
    alfa = site.chat("найди самый крупный платёж Альфе")["summary"].replace(" ", " ")
    assert "1 250,00 BYN, ООО Альфа" in alfa, alfa  # только платежи Альфе: общий крупнейший — Гамме
    small = site.chat("найди самый маленький платеж за ноябрь")["summary"].replace(" ", " ")
    assert small.startswith("Самая маленькая трата с 01.11.2026 по 30.11.2026: 840,50 BYN"), small
    top = site.chat("покажи три самых крупных платежа")
    rows = [line.replace(" ", " ") for line in top["view"]["more_text"]]
    assert top["summary"].startswith("Самые крупные траты") and top["summary"].endswith("— 3:"), top["summary"]
    assert [row.split(" BYN")[0] for row in rows] == ["6 750,80", "4 200,00", "3 400,00"], rows


FRESH = [
    ("Повтори последний платёж Бете", "confirmation_required", "ООО Бета"),
    ("Найди последний платёж Альфе", "answer", "Последний платёж ООО Альфа"),
    ("сколько у меня денег?", "answer", "44 780,00"),
    ("хватит ли денег на регулярные платежи", "answer", "Хватит"),
]


@pytest.mark.parametrize(("phrase", "kind", "must"), FRESH)
def test_new_request_while_a_question_waits(site, phrase, kind, must):
    """Помощник спросил «кому?» с вариантами, а человек написал новую просьбу целиком. «Последний» в ней — про платёж,
    а не «последний вариант из списка»: раньше «Повтори последний платёж Бете» отвечало последним платежом Гамме."""
    asked = site.chat("Найди последний платёж поставщику")
    assert asked["kind"] == "clarification" and len(asked["options"]) == 3
    r = site.chat(phrase, session_id=asked["session_id"])
    assert r["kind"] == kind and must in r["summary"].replace(" ", " "), (r["kind"], r["summary"])
    assert "Гамма" not in r["summary"].split("\n")[0]
    if kind == "confirmation_required":
        site.chat("нет", session_id=r["session_id"])
        site.chat("", session_id=r["session_id"], option_id="o2")


@pytest.mark.parametrize(("reply", "must"), [("Бете", "ООО Бета"), ("последний", "ООО Гамма"), ("ООО Альфа", "ООО Альфа")])
def test_short_reply_still_picks_the_option(site, reply, must):
    asked = site.chat("Найди последний платёж поставщику")
    r = site.chat(reply, session_id=asked["session_id"])
    assert r["summary"].startswith(f"Последний платёж {must}"), r["summary"]
