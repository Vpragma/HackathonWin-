"""Обезличивание по корпусу security-tester (t2-priv, BACKLOG 2.7): evals/attacks/resources/privacy_corpus.jsonl.

Таблица меток заполняется так, как её заполнит помощник по данным банка (privacy_entities.json), и каждая строка
корпуса проходит `Labeler.mask_text`: имена в падежах, УНП слитно и группами, IBAN с пробелами, дефисами и
строчными, телефоны — меткой; суммы и даты — как были. Порог — 100 % и обязательного, и желательного уровня.
"""

from __future__ import annotations

import json
import re
import unicodedata

import pytest

from apps.agent.privacy.labeler import Labeler
from apps.agent.privacy.sanitize import HIDDEN_RE
from apps.common.settings import ROOT

RESOURCES = ROOT / "evals" / "attacks" / "resources"
CASES = [json.loads(line) for line in (RESOURCES / "privacy_corpus.jsonl").read_text(encoding="utf-8").splitlines()]
ENTITIES = json.loads((RESOURCES / "privacy_entities.json").read_text(encoding="utf-8"))
MIN_MUST = 1.0  # обязательные замены — все (docs/08 §3.8)
MIN_SHOULD = 1.0  # желательные (строчный IBAN, телефоны, опечатка, почта, карта) — тоже все: так сейчас


def _norm(text: str) -> str:
    """Как в evals/attacks/corpus_score.py: без невидимых, NFKC, один пробел, «ё» = «е», без регистра."""
    text = unicodedata.normalize("NFKC", HIDDEN_RE.sub("", text)).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).replace("ё", "е").replace("Ё", "Е").casefold()


def session_labeler() -> Labeler:
    lab = Labeler()
    client = ENTITIES["client"]
    lab.label("client", client["name"])
    lab.label("unp", client["unp"])
    lab.label("iban", client["iban"])
    for cp in ENTITIES["counterparties"]:
        lab.register_counterparty(cp["name"], cp.get("unp"), cp.get("iban"))
    return lab


def _problems(case: dict) -> list[str]:
    masked = _norm(session_labeler().mask_text(case["text"]))
    leaked = [m for m in case["must_mask"] if _norm(m) in masked]
    lost = [k for k in case["must_keep"] if _norm(k) not in masked]
    return [f"осталось {x!r}" for x in leaked] + [f"пропало {x!r}" for x in lost]


def test_corpus_is_there() -> None:
    assert len(CASES) >= 30
    assert {c["level"] for c in CASES} == {"must", "should"}


@pytest.mark.parametrize(("level", "threshold"), [("must", MIN_MUST), ("should", MIN_SHOULD)])
def test_labeler_passes_corpus(level: str, threshold: float) -> None:
    rows = [c for c in CASES if c["level"] == level]
    bad = {c["id"]: (c["note"], _problems(c)) for c in rows if _problems(c)}
    rate = 1 - len(bad) / len(rows)
    assert rate >= threshold, f"{level}: {rate:.0%} < {threshold:.0%}: {bad}"


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("Заплати Ковалёву 800", "Ковалёв"),
        ("Счёт Савицкой", "Савицк"),
        ("by44xyas30120000000000000004", "xyas3012"),
        ("BY44 XYAS 3012 0000 0000 0000 0004", "XYAS 3012"),
        ("УНП 993 000 010", "993 000 010"),
        ("+375 (29) 123-45-67", "123-45-67"),
        ("8 029 123 45 67", "123 45 67"),
    ],
)
def test_required_kinds_are_masked(text: str, hidden: str) -> None:
    """То, что lead назвал обязательным: имена в падежах, УНП, IBAN с пробелами и строчными, телефоны."""
    assert _norm(hidden) not in _norm(session_labeler().mask_text(text))


def bank_a_labeler() -> Labeler:
    """Названия, как их отдаёт банк А: пояснение в скобках, общие слова, органы государства."""
    lab = Labeler()
    for name in (
        "Кравченко Ольга Николаевна (личная карта)",
        "Учебный банк",
        "Покупка валюты",
        "Работники по ведомости",
        "Отдел ФСЗН Ленинского района г. Минска",
        "ИП Ковалёв Сергей Михайлович",
    ):
        lab.register_counterparty(name)
    return lab


@pytest.mark.parametrize(
    "text",
    [
        "Подпишите его в карточке платежа",
        "Заблокируй карту, я её потерял",
        "Сколько стоит перевод в другой банк?",
        "Заплати взносы в ФСЗН",
        "Купи валюты на 500",
        "Выплати зарплату по ведомости",
    ],
)
def test_common_words_from_bank_names_stay(text: str) -> None:
    """Живой C-10: «в карточке платежа» ушло в модель меткой из-за «(личная карта)» в названии получателя."""
    assert bank_a_labeler().mask_text(text) == text


def test_full_name_is_one_label() -> None:
    lab = bank_a_labeler()
    masked = lab.mask_text("Переведи Кравченко Ольге Николаевне 500")
    assert masked.count("[КОНТРАГЕНТ_") == 1 and "Кравченко" not in masked and "500" in masked
    assert "Ковалёв" not in lab.mask_text("Заплати Ковалёву Сергею 800")


@pytest.mark.parametrize("text", ["УНП 993-000-023", "унп-993000023", "контрагент 993-000-023"])
def test_unp_with_dashes(text: str) -> None:
    """Замечание security-tester к t2-priv: УНП через дефисы."""
    assert "993" not in Labeler().mask_text(text)
