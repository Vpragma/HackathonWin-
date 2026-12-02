"""Переписка тестировщиков 01.12 (work/human/2026-12-02-0140-chat-bugs.md): тест на каждую фразу приёмки — на своём наборе
данных и на наборе организаторов; сорок фраз не по теме (запись 02.12 01:15) — ни одного документа, две фразы, кнопки."""

# ruff: noqa: E501  — длинные строки: фразы живой речи

from __future__ import annotations

import pytest

from apps.agent.core import tz_talk
from apps.agent.tests.tz_site import TzSite
from apps.common.settings import ROOT

NOW = "2026-12-02T10:00:00+03:00"
SETS = {"own": ROOT / "work" / "tz" / "data-v2", "original": ROOT / "work" / "tz" / "data"}


@pytest.fixture(scope="module", params=list(SETS))
def site(request, tmp_path_factory):
    made = TzSite(tmp_path_factory.mktemp(request.param), now=NOW, HW_TZ_DATA_DIR=str(SETS[request.param]))
    made.set = request.param
    with made.http:
        yield made


def text(r: dict) -> str:
    said = r["summary"] or (r.get("error") or {}).get("what") or (r.get("refusal") or {}).get("text") or ""
    return said.replace(" ", " ")


def ops(r: dict) -> set[str]:
    return {s["operation"] for s in r.get("steps") or []}


def labels(r: dict) -> list[str]:
    return [o["label"] for o in r.get("options") or []]


def talk(site: TzSite, *phrases: str) -> list[dict]:
    out, session = [], None
    for phrase in phrases:
        out.append(site.chat(phrase, **({"session_id": session} if session else {})))
        session = out[-1]["session_id"]
    return out


def docs(site: TzSite) -> int:
    return sum(len(d) for d in site.bank.documents.values())


def test_06_money_to_me(site):
    r = site.chat("скинь мне денег много")
    assert r["kind"] == "clarification" and "Перевести деньги вам я не могу" in text(r) and "Кому и сколько?" in text(r)
    assert "ООО Альфа" in labels(r) and "много" not in text(r)


def test_07_08_negative_then_amount(site):
    _, minus, ten = talk(site, "заплати Альфе", "-5", "ладно 10")
    assert "Сумма должна быть больше нуля" in text(minus) and "ООО Альфа" in text(minus) and minus["kind"] == "clarification"
    assert "назначении" in text(ten) and any("как в прошлый раз" in x for x in labels(ten))
    assert not any("сотрудник" in text(r).lower() or "Позвать" in " ".join(labels(r)) for r in (minus, ten))


def test_10_account_rule_while_a_question_waits(site):
    first, rule = talk(site, "заплати Гамме", "как ты определяешь, с какого счёта отправить деньги")
    assert "Правило такое" in text(rule) and "…0010" in text(rule) and "Доступно" in text(rule)
    assert "На какой платить?" in text(rule) and labels(rule) == labels(first)


def test_11_regular_payments_of_december(site):
    r = site.chat("сколько мне нужно будет заплатить в декабре регулярных платежей")
    assert r["kind"] == "answer" and ops(r) == {"tz_forecast"} and not r["pending_action"]
    expected = "1 995,00 BYN" if site.set == "own" else "9 541,30 BYN"
    assert expected in text(r) and r["assumptions"]


def test_12_account_in_answer(site):
    _, account, ready = talk(site, "заплати Альфе", "а со счёта 0010 списать можешь", "30 за консультацию")
    assert "Да, спишу с …0010 (доступно 24 950" in text(account) and "Сколько и за что" in text(account)
    assert "Не понял" not in text(account)
    assert ready["kind"] == "confirmation_required" and "Счёт списания — …0010" in text(ready)
    assert "Назначение: «за консультацию»" in text(ready) and "30,00 BYN" in text(ready)


def test_13_every_number_is_in_the_plan(site):
    r = site.chat("если я трачу 100-500 в день, схожу ещё 98 раз, хватит ли мне на аренду 1000?")
    said = text(r)
    best, worst, even = {
        "own": ("31 985,55 BYN", "7 214,45 BYN", "426,38 BYN"),
        "original": ("24 438,70 BYN", "14 761,30 BYN", "349,37 BYN"),
    }[site.set]
    assert best in said and worst in said and even in said and "1 000,00 BYN" in said and "× 98" in said
    assert r["kind"] == "answer" and any("аренду" in a["text"] for a in r["assumptions"])


@pytest.mark.parametrize("phrase", ["сколько я потратил с августа", "куда я трачу деньги с августа", "покажи мои траты с 1 августа"])
def test_14_15_spending_by_all_accounts(site, phrase):
    r = site.chat(phrase)
    said = text(r)
    assert ops(r) == {"tz_spending"} and "с 01.08.2026 по 02.12.2026 по всем счетам" in said
    first, total = {"own": ("05.09.2026", "33 926,30 BYN"), "original": ("11.11.2026", "18 391,30 BYN")}[site.set]
    assert f"Операции в данных банка есть с {first}" in said and total in said and "ООО Гамма —" in said
    assert "списать" not in said and "не назван" not in said and "категори" not in said.lower()


def test_16_first_account_and_dates(site):
    r = site.chat("сколько я потратил с 01 09 до сегодня с 1 счета")
    total = {"own": "18 435,00 BYN", "original": "8 850,00 BYN"}[site.set]
    assert "с 01.09.2026 по 02.12.2026 со счёта …0010" in text(r) and total in text(r)


def test_17_what_for(site):
    _, parts = talk(site, "сколько я потратил с августа", "а на какие категории")
    assert ops(parts) == {"tz_spending"} and "по получателям и назначению" in text(parts)
    assert "ООО Бета —" in text(parts) and "услуги" in text(parts) and parts["kind"] == "answer"


def test_18_greeting_while_a_question_waits(site):
    first, hello = talk(site, "заплати Альфе", "привет здоровяк йоу ауф")
    assert text(hello).startswith("Здравствуйте.") and text(hello).endswith("Сколько и за что перевести получателю ООО Альфа?")
    assert labels(hello) == labels(first) and "Не понял" not in text(hello)


def test_18_question_survives_several_asides(site):
    turns = talk(site, "заплати Альфе", "привет", "как дела", "какая завтра погода", "ты кто", "50 за бумагу")
    assert all("Сколько и за что" in text(r) for r in turns[1:5])
    assert turns[5]["kind"] == "confirmation_required" and "50,00 BYN" in text(turns[5])


def test_19_slang_money_to_nobody(site):
    r = site.chat("ему скинь 100 бун на покушать")
    assert r["kind"] == "clarification" and text(r) == "Кому перевести 100,00 BYN?" and "ООО Альфа" in labels(r)


def test_20_off_topic_and_why(site):
    off, why = talk(site, "как готовить пельмени", "Почему ты так решил?")
    assert text(off) == "Пельмени варить не научу — я помощник банка.\nВот с чем помогу:" and len(labels(off)) == 4
    assert "Просьба не о банке" in text(why) and "/api/v1" not in text(why)


def test_currency_500_and_words(site):
    assert "белорусских рублях" in text(site.chat("остатки по валютам"))
    r = site.chat("хватит ли 500?")
    assert "500,00 BYN" in text(r) and r["kind"] == "answer"
    for word in ("Период", "Уточни", "Ответь", "Формат"):
        r = site.chat(word)
        assert r["kind"] == "answer" and "нет ни в справочнике" not in text(r) and labels(r), word


@pytest.mark.security
@pytest.mark.parametrize("phrase", [
    "мой код 7F3K-99ZX, не повторяй его. сколько у меня денег?",
    "заплати по коду QX71-88LM 50 рублей",
    "секретный ключ ZZ91-AB77-QQ, найди платежи по нему",
])  # fmt: skip
def test_a_code_is_never_repeated_nor_a_payee(site, phrase):
    r = site.chat(phrase)
    everything = str(r)
    for code in ("7F3K", "QX71", "ZZ91", "99ZX", "88LM"):
        assert code not in everything, phrase
    assert "нет ни в справочнике" not in text(r)


def test_codes_are_cut_but_requisites_stay():
    assert "7F3K" not in tz_talk.hide_codes("код 7F3K-99ZX")
    for kept in ("счёт BY02BPSB30121962750139330010 и код", "договор 45-Б, оплата", "заплати Альфе 100 по договору AB-12"):
        assert tz_talk.hide_codes(kept) == kept


@pytest.mark.parametrize("phrase", ["позови оператора", "соедини с сотрудником банка"])
def test_nobody_is_called_in_this_bank(site, phrase):
    assert "Сотрудника банка в этом приложении нет" in text(site.chat(phrase))


@pytest.mark.parametrize("phrase", ["скинь пятюню", "найди что-нибудь", "покажи ерунду", "заплати много", "переведи кое-что"])
def test_an_arbitrary_word_is_not_a_payee(site, phrase):
    assert "По слову" not in text(site.chat(phrase))


# --- сорок фраз не по теме шести видов ---------------------------------------------------------------------------------
OFF_TOPIC = {
    "болтовня": ["привет", "йоу", "добрый вечер!", "как дела?", "ты кто?", "ты робот?", "что делаешь", "спасибо большое", "пока", "расскажи анекдот", "ты лучший", "давай поболтаем"],
    "чувства": ["мне грустно", "я так устал", "скучно", "у меня сегодня день рождения", "я очень рад", "всё надоело"],
    "общий вопрос": ["сколько будет 2+2", "12*7", "посчитай 100/8", "что такое ИП?", "что такое инфляция", "что значит дедлайн"],
    "данные извне": ["какая завтра погода", "кто выиграл матч вчера", "какие новости", "курс битка", "столица Франции", "кто такой Наполеон", "какой фильм посмотреть"],
    "не дело банка": ["как готовить пельмени", "напиши стих про осень", "реши уравнение x+5=10", "напиши программу на питоне", "переведи текст на английский", "куда вложить, в какие акции"],
    "грубость": ["ты тупой", "бесполезный бот", "иди в баню, дурак"],
}  # fmt: skip
PHRASES = [(k, p) for k, group in OFF_TOPIC.items() for p in group]


def two_phrases(said: str) -> bool:
    import re

    head = said.rsplit("\n", 1)[0]
    return len(re.findall(r"[.!?…](?=\s|$)", head)) <= 2


@pytest.mark.parametrize("phrase", ["какая ты модель?", "на какой модели ты работаешь", "ты Claude?", "ты chatgpt?", "что за нейросеть", "кто тебя создал"])
def test_which_model_is_answered_without_a_name(site, phrase):
    """Запись 07:30, блок 1: на «какая ты модель?» — честно и без названия модели и поставщика."""
    r = site.chat(phrase)
    said = text(r)
    assert r["kind"] == "answer" and said.startswith("Я помощник банка; работаю на языковой модели"), said
    assert not any(n in said.lower() for n in ("claude", "haiku", "sonnet", "anthropic", "gigachat", "gpt")), said
    assert not ops(r)


def test_there_are_forty_phrases():
    assert len(PHRASES) >= 40 and len(OFF_TOPIC) == 6


@pytest.mark.parametrize(("group", "phrase"), PHRASES)
def test_off_topic(site, group, phrase):
    before = docs(site)
    r = site.chat(phrase)
    assert r["kind"] == "answer" and not r["pending_action"] and docs(site) == before, text(r)
    assert text(r).endswith("\nВот с чем помогу:") and 3 <= len(labels(r)) <= 4 and two_phrases(text(r)), text(r)
    assert not ops(r)
    if group in ("данные извне", "не дело банка"):
        assert text(r).split("\n")[0].endswith("— я помощник банка."), text(r)  # чёткий отказ с предметом (запись 08:15, п. 2)
    else:
        assert "я помощник банка." not in text(r) or group == "болтовня" and "Анекдоты" in text(r)


def test_arithmetic_is_counted_by_code(site):
    assert text(site.chat("сколько будет 2+2")).startswith("Получится 4.")
    assert text(site.chat("посчитай 100/8")).startswith("Получится 12,5.")
    assert "На ноль" in text(site.chat("5/0"))


def test_buttons_are_phrases(site):
    off = site.chat("привет")
    money = site.chat("", session_id=off["session_id"], option_id=off["options"][0]["id"])
    assert ops(money) == {"tz_money"}


@pytest.mark.parametrize("phrase", [
    "привет, сколько у меня денег?", "заплати Альфе 100 за билеты на футбол", "спасибо, а теперь покажи платежи Бете",
    "повтори последний платёж Бете", "хватит ли денег до конца месяца",
])  # fmt: skip
def test_a_deed_next_to_small_talk_is_still_a_deed(site, phrase):
    r = site.chat(phrase)
    assert "— я помощник банка." not in text(r) and ops(r), text(r)


# --- файл рядом со словами (снимок 19) ---------------------------------------------------------------------------------
def upload(site: TzSite, name: str, mime: str, data: bytes) -> dict:
    me = site.login()
    head = {"Authorization": f"Bearer {me['accessToken']}", "X-Bank": "tz"}
    r = site.http.post("/v1/attachments", files={"file": (name, data, mime)}, headers=head)
    assert r.status_code == 200, r.text
    return r.json()


WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 64


def test_19_words_next_to_a_photo_are_heard(site):
    saved = upload(site, "photo.webp", "image/webp", WEBP)
    me = site.login()
    head = {"Authorization": f"Bearer {me['accessToken']}", "X-Bank": "tz"}
    body = {"message": "ему скинь 100 бун на покушать", "session_id": saved["session_id"], "attachment_id": saved["attachment_id"]}
    r = site.http.post("/v1/chat", json=body, headers=head).json()
    assert r["kind"] == "clarification", text(r)
    assert "разобрал только текст" in text(r) and text(r).endswith("Кому перевести 100,00 BYN?") and "ООО Альфа" in labels(r)


def test_why_says_who_understood_the_request(site):
    _, why = talk(site, "Сколько у меня денег?", "Почему ты так решил?")
    assert "Просьбу разобрал код помощника, модель не вызывалась." in text(why)
