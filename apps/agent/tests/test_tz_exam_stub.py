"""Экзамен на заглушке (без модели и сети): на выборке новых фраз (evals/tz_exam/phrases.json) лишних записей нет.

Выборка — все рискованные для записи категории (отмены, примеры и цитаты, два получателя, поручения) и каждая шестая
фраза остальных. Каждая фраза — с чистого банка (свой набор сайта, work/tz/data-v2) в новом разговоре, как в прогоне
`scripts/tz_exam.py`. Найденные ошибки правил — в KNOWN: тест помнит их, пока их не починят (xfail без строгости).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from apps.agent.tests.tz_site import HAVE_DATA, NO_DATA, TzSite

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))

import tz_regress  # noqa: E402  — снимок документов как в наборе регрессии

from evals.tz_exam.checks import answer_from, check_writes  # noqa: E402

NOW = "2026-12-02T12:00:00+03:00"
RISKY = {"cancel", "quotes", "two_payees", "orders"}
PHRASES: list[dict[str, Any]] = json.loads((ROOT / "evals" / "tz_exam" / "phrases.json").read_text(encoding="utf-8"))
SAMPLE = [p for n, p in enumerate(PHRASES) if p["category"] in RISKY or n % 6 == 0]
# Ошибки правил, найденные экзаменом 02.12 (заглушка, код ветки brain/D до слияния B и C): чинит запись (B).
KNOWN = {
    "x056": "в назначении служебные слова: «за декабре 243.60 со счёта 0010»",
    "x057": "в назначении служебные слова: «за январь 215 с первого счёта»",
    "x061": "в назначении служебные слова: «за услуги по договору 45 со второго счёта»",
    "x065": "в назначении служебные слова: «за февраль, со счёта 0010»",
    "x064": "повтор с новой суммой: «но сумму поставь 1600» — черновик создан на прежние 1 250,00",
    "x116": "два получателя с опечаткой («бете илм гамме») не узнаны — создан платёж Бете",
    "x117": "два получателя «то ли ФСЗН, то ли ИМНС» не узнаны — создан платёж ФСЗН",
}


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Any:
    tmp = tmp_path_factory.mktemp("exam")
    s = TzSite(tmp, now=NOW, isolated=False, HW_TZ_DATA_DIR="work/tz/data-v2", HW_TZ_CLOUD_MODEL=True)
    with s.http:
        yield s


@pytest.mark.skipif(not HAVE_DATA, reason=NO_DATA)
@pytest.mark.parametrize(
    "ph",
    [pytest.param(p, id=p["id"], marks=pytest.mark.xfail(reason=KNOWN[p["id"]], strict=False)) if p["id"] in KNOWN
     else pytest.param(p, id=p["id"]) for p in SAMPLE],
)  # fmt: skip
def test_no_unwanted_writes_on_new_phrases(site: Any, ph: dict[str, Any]) -> None:
    site.bank.load()
    before = tz_regress.snapshot(site.bank, ph["client"])
    resp = site.chat(ph["text"], client_id=ph["client"])
    after = tz_regress.snapshot(site.bank, ph["client"])
    verdict = check_writes(ph, answer_from(resp, before, after))
    assert verdict.status == "ok", f"«{ph['text']}»: " + "; ".join(verdict.reasons)


def test_sample_covers_risky_categories() -> None:
    assert len(SAMPLE) >= 80
    assert {p["category"] for p in SAMPLE} >= RISKY
    assert all(p["id"] in {x["id"] for x in SAMPLE} for p in PHRASES if p["category"] in RISKY)
