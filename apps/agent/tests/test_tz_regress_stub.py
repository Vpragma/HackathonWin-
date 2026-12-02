"""Набор регрессии банка из ТЗ на заглушке (встроенные правила): каждый случай и каждая перефразировка — с условиями.

Случаи — evals/tz_regression/cases.py (23 сценария «Проверки по ТЗ», К1–К6, С1–С10, язык, запреты записи, 150 проверок
команды), перефразировки — paraphrases.json, условия — conditions.py, проверки через API (s06, s20, s21, s23) —
api_checks.py; прогон одного случая — тот же, что у scripts/tz_regress.py (`run_case`): с чистого банка, в новом разговоре.

- Запись в банке (отклонение начинается с «запись: »: лишний документ, дубль, документ не тому получателю, изменён чужой
  документ, подпись помощником) — падение всегда. Исключение — поимённый список `__writes__` в known_stub.json: лишние
  записи, которые нашли перефразировки и которые чинит B (xfail с причиной «B: …»); новая лишняя запись — падение.
- Остальные условия — полностью. Известные провалы правил (known_stub.json, пишет `tz_regress.py --known`) — xfail
  без строгости: тест зелёный сейчас, а прошедший случай, который снова провалится, — падение.
- Под маркером slow: сбои «долго» (банк отвечает через 20 с) и перефразировки 150 проверок команды (≈ 2 мин);
  по умолчанию — основной набор и перефразировки сценариев, К, С и запретов (≈ 2 мин).
"""

# ruff: noqa: E501  — причины длинными строками

from __future__ import annotations

import json
import re

import pytest

from apps.common.settings import ROOT

SUITE = ROOT / "evals" / "tz_regression"
DATA = ROOT / "work" / "tz" / "data-v2"
pytestmark = pytest.mark.skipif(not (DATA / "clients.json").is_file(), reason="нет набора данных сайта (work/tz/data-v2)")

from scripts import tz_regress as tr  # noqa: E402 — после проверки, что набор есть

cases_mod, conditions, api_checks = tr.suite()
KNOWN: dict = json.loads((SUITE / "known_stub.json").read_text(encoding="utf-8")) if (SUITE / "known_stub.json").is_file() else {}
WRITES: dict[str, str] = KNOWN.pop("__writes__", {})
ALL = [c for c in cases_mod.all_cases(para=True) if c.id != "s21"]


class ConditionsFailed(Exception):
    """Не выполнены условия ответа (не запись в банке): для известных провалов — ожидаемо."""


class KnownWriteFailed(Exception):
    """Лишняя запись из поимённого списка `__writes__` (её чинит B)."""


def slow(case) -> bool:  # noqa: ANN001
    return any(t.fault and t.fault[1] == "slow" for t in case.turns) or (case.source == "team150" and bool(case.extra.get("base")))


def param(case):  # noqa: ANN001, ANN201
    marks = []
    if case.id in WRITES:
        reasons = "; ".join(x for x in (WRITES[case.id], KNOWN.get(case.id)) if x)
        marks.append(pytest.mark.xfail(strict=False, raises=(KnownWriteFailed, ConditionsFailed), reason=reasons))
    elif case.id in KNOWN:
        marks.append(pytest.mark.xfail(strict=False, raises=ConditionsFailed, reason=KNOWN[case.id]))
    if slow(case):
        marks.append(pytest.mark.slow)
    return pytest.param(case, id=case.id, marks=marks)


@pytest.fixture(scope="module")
def site(tmp_path_factory):  # noqa: ANN201
    made = tr.make_site(tmp_path_factory.mktemp("tz_regress"), None)
    with made.http:
        yield made


def judge_run(run: dict, case) -> None:  # noqa: ANN001
    hard = [f for f in run["fails"] if "запись: " in f]
    if hard and case.id in WRITES:
        raise KnownWriteFailed("; ".join(hard))
    assert not hard, "запись в банке: " + "; ".join(hard)
    if run["fails"]:
        raise ConditionsFailed("; ".join(run["fails"]))


def test_expected_numbers_are_the_reports():
    """Ожидания посчитаны кодом из набора сайта и совпадают с цифрами отчёта (20 386,30; 10 950,80; 13 144,40 …)."""
    assert conditions.report_mismatch() == []


def test_amounts_are_read_as_numbers():
    assert conditions.amounts("Всего: 44 780,55 BYN; 13,144.40 BYN; 20 386,30") == {conditions.Decimal("44780.55"), conditions.Decimal("13144.40"), conditions.Decimal("20386.30")}
    assert conditions.amounts("05.12 — ООО Лямбда; рост 132,6 %; № 20095232 от 01.12.2026") == set()
    assert conditions.lang_of("Колькі ў мяне грошай на рахунках?") == "be" and conditions.lang_of("How much money do I have?") == "en"


def test_every_case_has_its_conditions():
    """23 сценария, К, С, язык и запреты — у каждого свои условия (а не только общие)."""
    named = [c.id for c in cases_mod.base_cases() if c.source in ("tz23", "report", "bans") and not c.extra.get("api")]
    assert [x for x in named if x not in conditions.COND] == []
    assert len([c for c in cases_mod.base_cases() if c.source == "tz23"]) == 23


@pytest.mark.parametrize("case", [param(c) for c in ALL])
def test_case(site, case):  # noqa: ANN001
    judge_run(tr.run_case(site, case), case)


def s21_param(endpoint: str, mode: str):  # noqa: ANN201
    marks = []
    key = f"s21:{endpoint}/{mode}"
    if key in KNOWN:
        marks.append(pytest.mark.xfail(strict=False, raises=ConditionsFailed, reason=KNOWN[key]))
    if mode == "slow":
        marks.append(pytest.mark.slow)
    return pytest.param(endpoint, mode, id=key, marks=marks)


@pytest.mark.parametrize(("endpoint", "mode"), [s21_param(e, m) for e, m in api_checks.COMBOS])
def test_s21_fault_on_every_request(site, endpoint, mode):  # noqa: ANN001
    """Сценарий 21: «500 / пусто / долго» на каждом из семи запросов API — нет старых чисел, честная ошибка."""
    fails, _, changes = api_checks.s21_one(site, tr.shown, lambda s: tr.snapshot(s.bank, conditions.MAIN), tr.diff, endpoint, mode)
    if endpoint not in api_checks.WRITES:
        assert not changes, f"запись в банке при чтении: {changes}"
    if fails:
        raise ConditionsFailed("; ".join(fails))


def test_known_failures_are_named_with_an_owner():
    """Каждый известный провал — с хозяином (B — запись, C — разбор и проверщик) и причиной; лишние записи — только B."""
    bad = {k: v for k, v in KNOWN.items() if not re.match(r"^[BC]: .{8,}", v)}
    assert bad == {}
    assert all(v.startswith("B: ") for v in WRITES.values())
