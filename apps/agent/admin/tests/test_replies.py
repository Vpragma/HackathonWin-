"""Ответ своими словами на вопрос помощника: валюта, период, получатель, новая сумма (карта покрытия, «ответ на вопрос»)."""

# ruff: noqa: E501  — длинные строки: живая речь

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.agent.admin.tests.test_button_chains import Talk
from apps.agent.admin.tests.test_button_chains_b import SiteB


@pytest.fixture(scope="module")
def both(tmp_path_factory):
    site = SiteB(tmp_path_factory.mktemp("replies"))
    site.bank_a = TestClient(site.banks["a"])
    with site.client:
        yield site


def talk(site: SiteB, bank: str) -> Talk:
    got = (site.bank_a if bank == "a" else site.bank_client).post("/v1/auth/guest-login", json={}).json()
    return Talk(site, got["access_token"], bank="b" if bank == "b" else "")  # type: ignore[arg-type]


CASES = [
    # валюта в ответе о сумме: спросить про пересчёт, а не взять 70 как рубли
    ("a", "кинь 50 баксов ковалёву за аренду", "нет, 70 баксов", "clarification", "70,00 USD"),
    ("a", "заплати ковалеву за аренду", "50 баксов", "clarification", "50,00 USD"),
    ("a", "заплати ковалеву за аренду", "150 рублей", "confirmation_required", "150,00 BYN"),
    # период словами: эти даты, а не последние тридцать дней
    ("a", "Сколько я потратил в последнем месяце?", "за ноябрь", "answer", "С 01.11.2026 по 30.11.2026"),
    ("a", "Сколько я потратил в последнем месяце?", "нет, за октябрь", "answer", "С 01.10.2026 по 31.10.2026"),
    ("b", "Сколько я потратил в последнем месяце?", "за октябрь", "answer", "С 01.10.2026 по 31.10.2026"),
    # получатель, которого нет среди вариантов, назначение и новая сумма рядом с ним
    ("b", "заплати 300", "лапа-фарм за вакцины", "confirmation_required", "ООО «Лапа-Фарм», 300,00"),
    ("a", "заплати 300", "техноинструменту за дрель", "confirmation_required", "ООО «ТехноИнструмент», 300,00"),
    ("a", "заплати 300", "ковалёву за аренду", "confirmation_required", "Ковалёв Сергей Михайлович, 300,00"),
    ("a", "заплати 300", "савицкому олегу 350 за доставку", "confirmation_required", "Савицкий Олег Петрович, 350,00"),
    ("a", "заплати 300", "ковалёву 350 за аренду", "confirmation_required", "Ковалёв Сергей Михайлович, 350,00"),
    ("a", "заплати 300", "заплати лучше ковалёву 100 за аренду", "confirmation_required", "Ковалёв Сергей Михайлович, 100,00"),
    ("a", "заплати 300", "савицкому", "clarification", "несколько похожих"),  # однофамильцы — вопрос, а не выбор наугад
    ("a", "заплати 300 за ремонт", "993000023", "confirmation_required", "Ковалёв Сергей Михайлович, 300,00"),  # УНП — не сумма
]


@pytest.mark.parametrize(("bank", "asked", "said", "kind", "has"), CASES, ids=lambda x: str(x))
def test_reply_in_own_words(both, bank, asked, said, kind, has):
    t = talk(both, bank)
    assert t.send(asked)["kind"] == "clarification"
    done = t.send(said)
    assert done["kind"] == kind and has in done["summary"].replace("\xa0", " "), (done["summary"], done["error"])
