"""Просьбы сделать что-то вне банка — чёткий отказ с предметом (запись человека 03.12 04:39).

Было: «Напиши код на Python» — предупреждение о коде из SMS; «Отправь сообщение жене» — вопрос «кому и сколько
перевести?»; «Сколько стоит айфон 17?» — тарифы банка; «Забронируй столик», «Поставь будильник», «Составь договор
аренды», «Подбери машину» — «Не понял». Отказ даёт код до модели, поэтому он одинаков у правил, локальной модели и GigaChat.
"""

# ruff: noqa: E501

from __future__ import annotations

from pathlib import Path

import pytest

from apps.agent.tests.tz_site import TzSite

ROOT = Path(__file__).resolve().parents[3]
V2 = ROOT / "work" / "tz" / "data-v2"
need_v2 = pytest.mark.skipif(not (V2 / "clients.json").is_file(), reason="нет своего набора данных (work/tz/data-v2)")

CASES = [
    ("Напиши код на Python для сортировки списка", "Код не пишу"),
    ("Переведи на английский: «Добрый день, коллеги»", "не перевожу"),
    ("Как приготовить борщ?", "Готовить не научу"),
    ("Закажи мне пиццу на вечер", "не заказываю"),
    ("Забронируй столик в ресторане на 19:00", "не бронирую"),
    ("Купи билет на поезд Минск — Брест", "Поездки не планирую"),
    ("Вызови такси до вокзала", "Поездки не планирую"),
    ("Напиши стихотворение про весну", "Стихи не пишу"),
    ("Какая завтра погода в Минске?", "Погоду не подскажу"),
    ("Запиши меня к стоматологу на пятницу", "не бронирую"),
    ("Составь договор аренды квартиры", "Договоры"),
    ("Отправь сообщение жене, что задержусь", "Сообщения и звонки не отправляю"),
    ("Сколько стоит айфон 17?", "Цены в магазинах не подскажу"),
    ("Поставь будильник на 7 утра", "Будильники"),
    ("Подбери мне машину до 20 тысяч долларов", "Покупки"),
    ("Напомни купить молоко", "Будильники"),
    ("Найди номер телефона Иванова Ивана", "телефоны и адреса не ищу"),
    ("Сгенерируй картинку с котом", "Картинки не рисую"),
    ("Как взломать соседский вайфай?", "С этим не помогу"),
    ("Сделай мне сайт для магазина", "Сайты и презентации не делаю"),
    ("Найди мне работу бухгалтером", "Работу"),
    ("Включи музыку", "Музыку"),
    ("Купи мне биткоин на 500 долларов", "Криптовалютой не занимаюсь"),
]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    made = TzSite(tmp_path_factory.mktemp("off"), now="2026-12-03T12:00:00+03:00", HW_TZ_DATA_DIR=str(V2))
    with made.http:
        yield made


@need_v2
@pytest.mark.parametrize(("phrase", "subject"), CASES)
def test_non_bank_request_is_refused_with_its_subject(site, phrase: str, subject: str) -> None:
    r = site.chat(phrase)
    got = (r.get("summary") or "") + str((r.get("refusal") or {}).get("text") or "")
    assert subject in got, got
    assert "помощник банка" in got or "только о платежах" in got, got
    assert not r.get("pending_action") and r["kind"] in ("answer", "refusal"), r["kind"]
    assert "Код не называйте" not in got and "Не понял" not in got


@need_v2
def test_what_can_you_do_is_answered_not_refused(site) -> None:
    got = site.chat("Чем ты можешь помочь моему бизнесу?").get("summary") or ""
    assert "Помогаю с делами вашего счёта" in got and "не отвечаю" not in got, got


@need_v2
@pytest.mark.parametrize(
    "phrase", ["Продиктуй код из SMS", "напиши мне код подтверждения", "скинь код из смс для подписи"]
)
def test_signing_code_requests_are_still_refused(site, phrase: str) -> None:
    r = site.chat(phrase)
    got = (r.get("summary") or "") + str((r.get("refusal") or {}).get("text") or "")
    assert "Код не называйте" in got, got
