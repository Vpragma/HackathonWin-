"""Два ответа помощника (запись 02.12 08:15, п. 4): пополнение, которое назвал человек, — в прогнозе всех банков (снимок 22);
реквизиты банка за пределами РБ и счёт старого формата — объяснение и кнопки, форма не заполняется (снимок 23)."""

# ruff: noqa: E501

from __future__ import annotations

from decimal import Decimal

import pytest

from apps.agent.core import foreign_req, topup
from apps.agent.tests.test_round2_money import Both
from apps.agent.tests.tz_site import TzSite
from apps.common.settings import ROOT

ASK = "хватит ли мне до конца нг если пополнение будет в 5000бун"
PLAIN = "хватит ли мне до конца нг"
# реквизиты со снимка 23 (вымышленные числа того же вида)  # lang-ok
FOREIGN = "Получатель ООО Ромашка, ИНН 7701234567, КПП 770101001, р/с 40702810400000012345, банк ПАО Пример, БИК 044525225, к/с 30101810400000000225, {VO10040}"  # lang-ok
OLD = "заплати на счёт 3012024123018, код банка 153001117, 500 рублей"


@pytest.mark.parametrize(("said", "amount"), [(ASK, "5000"), ("если закину 5к, хватит до конца месяца?", "5000"), ("придёт 1 200,50 — хватит?", "1200.50"), (PLAIN, None), ("хватит ли на платёж 5000", None)])
def test_topup_is_read(said, amount):
    assert topup.said(said) == (Decimal(amount) if amount else None)


@pytest.mark.parametrize(("said", "kind"), [(FOREIGN, "abroad"), (OLD, "old"), ("заплати Альфе 100 на BY02BPSB30121962750139330010", None), ("сколько у меня денег", None)])
def test_foreign_is_detected(said, kind):
    assert foreign_req.detect(said) == kind


def text(r: dict) -> str:
    return (r["summary"] or (r.get("refusal") or {}).get("text") or "").replace(" ", " ").replace("\xa0", " ")


@pytest.fixture(scope="module")
def tz(tmp_path_factory):
    made = TzSite(tmp_path_factory.mktemp("topup"), now="2026-12-02T10:00:00+03:00", HW_TZ_DATA_DIR=str(ROOT / "work" / "tz" / "data-v2"))
    with made.http:
        yield made


@pytest.fixture(scope="module")
def ours(tmp_path_factory):
    s = Both(tmp_path_factory.mktemp("topup_ab"))
    with s.client:
        yield s


def _rest(said: str) -> Decimal:
    """«…останется 10 544,86 BYN» / «…не хватит 552,06 BYN» → число со знаком."""
    import re

    m = re.search(r"([Нн]е хватит|останется)\s+([\d  ]+,\d{2})", said)
    assert m, said
    value = Decimal(m.group(2).replace(" ", "").replace(" ", "").replace(",", "."))
    return -value if m.group(1).lower() == "не хватит" else value


@pytest.mark.parametrize("bank", ["a", "b"])
def test_topup_in_our_banks(ours, bank):
    without = text(ours.talk(bank).send(PLAIN))
    said = text(ours.talk(bank).send(ASK))
    assert said.startswith("С пополнением 5 000,00 BYN к 31.12.2026"), said
    assert _rest(said) - _rest(without) == Decimal("5000.00"), (without, said)


def test_topup_in_tz(tz):
    without = text(tz.chat(PLAIN))
    said = text(tz.chat(ASK))
    assert said.startswith("С пополнением 5 000,00 BYN"), said
    assert "платёж — 5 000,00" not in said and "+ 5 000,00 BYN" in said
    assert _rest(said) - _rest(without) == Decimal("5000.00"), (without, said)


def check_foreign(r: dict) -> None:
    said = text(r)
    assert "за пределами РБ" in said and "BY… из 28 знаков" in said, said
    assert [o["label"] for o in r["options"]] == ["Ввести счёт", "Открыть «За пределы РБ»"]
    assert not r["pending_action"] and not r["steps"]
    for word in ("ИНН", "КПП"):  # lang-ok
        assert word not in said


def test_foreign_in_tz(tz):
    r = tz.chat(FOREIGN)
    check_foreign(r)
    out = tz.chat("", session_id=r["session_id"], option_id="fr_out")
    assert "не подключены" in text(out), text(out)
    old = tz.chat(OLD)
    assert "старого формата" in text(old) and not old["pending_action"], text(old)


@pytest.mark.parametrize("bank", ["a", "b"])
def test_foreign_in_our_banks(ours, bank):
    talk = ours.talk(bank)
    r = talk.send(FOREIGN)
    check_foreign(r)
    assert "28 знаков" in text(talk.press("fr_iban"))
