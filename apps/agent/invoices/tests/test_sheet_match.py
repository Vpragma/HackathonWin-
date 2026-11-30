"""Кто получатель строки ведомости: счёт и УНП, потом название; спорят или похожих несколько — не выбираем сами."""

from __future__ import annotations

from datetime import date

import pytest

from apps.agent.invoices.sheet import SheetRow
from apps.agent.invoices.sheet_match import find, fits, mixed_script
from apps.common.bank import Counterparty
from apps.mockbank.seed import generate

KOVALEV_IBAN = "BY91XUCB30130000000000000005"
STRANGE_IBAN = "BY44XYAS30120000000000000777"
BOOK = [
    Counterparty(id=c.id, name=c.name, unp=c.unp, iban=c.iban, bic=c.bic, bank_name="", kind=c.kind)
    for c in generate(date(2026, 11, 25), 42).counterparties
    if c.client_id == "cl_main"
]
FAKE = Counterparty(
    id="cp_fake", name="ООО «Белмебeльторг»", unp="993000999", iban="BY98XZOR30120000000000000999", bic="XZORBY2X",
    bank_name="", kind="legal",
)


def look(payee: str = "", unp: str = "", iban: str = "", book=None):
    return find(SheetRow(n=2, payee=payee, unp=unp, iban=iban), BOOK if book is None else book)


@pytest.mark.parametrize(
    ("name", "cp_id"),
    [
        ("ООО «Белмебельторг»", "cp_belmebeltorg"), ("Белмебельторг", "cp_belmebeltorg"),
        ('ООО "Белмебельторг"', "cp_belmebeltorg"), ("ИП Ковалёв Сергей Михайлович", "cp_kovalev"),
        ("Ковалёв", "cp_kovalev"), ("Ковалев С.М.", "cp_kovalev"), ("Ковалёву", "cp_kovalev"),
        ("Савицкий О. П.", "cp_savitsky_o"), ("Савицкий Алексей", "cp_savitsky_a"),
        ("ООО «Стройдрев»", "cp_stroydrev"), ("СтройДревПром", "cp_stroydrevprom"), ("Лак краска", "cp_lakkraska"),
        ("ООО «Связь-Онлайн»", "cp_svyaz"), ("Отдел ФСЗН Ленинского района г. Минска", "cp_fszn"),
        ("Росток", "cp_rostok"), ("Бухгалтер Профи", "cp_buhprofi"),
    ],
)  # fmt: skip
def test_name_that_is_clear(name: str, cp_id: str) -> None:
    got = look(name)
    assert got.cp is not None and got.cp.id == cp_id and not got.problem and not got.options


@pytest.mark.parametrize(
    ("name", "ids"),
    [
        ("Савицкий", {"cp_savitsky_o", "cp_savitsky_a"}),  # однофамильцы
        ("Стройдрев", {"cp_stroydrev", "cp_stroydrevprom"}),  # двойник с тем же началом
        ("Кавалёв", {"cp_kovalev"}),  # опечатка: «это он?»
        ("ООО «Стеклодекор»", {"cp_steklodekor"}),  # в справочнике — ЧУП
    ],
)
def test_twins_and_typos_are_a_question(name: str, ids: set[str]) -> None:
    got = look(name)
    assert got.cp is None and not got.problem and {c.id for c in got.options} == ids


@pytest.mark.parametrize(
    ("name", "problem"),
    [
        ("ООО «Ромашка»", "not_in_book"), ("Evolution", "not_in_book"), ("Мастер", "not_in_book"),
        ("ИП Ковалёв Иван Петрович", "name_differs"), ("Ковалёв И. П.", "name_differs"),
        ("ООО «Белмебельторг Плюс»", "name_differs"), ("ООО «Белмебeльторг»", "mixed_script"),
        ("Савицкий Иван", "name_differs"),
    ],
)  # fmt: skip
def test_name_that_is_not_ours(name: str, problem: str) -> None:
    got = look(name)
    assert got.cp is None and got.problem == problem and not got.options


@pytest.mark.security
def test_lookalike_name_in_the_directory_is_never_chosen_silently() -> None:
    """«Белмебeльторг» с латинской «e» уже в справочнике: по названию не выбираем ни настоящего, ни поддельного."""
    for name in ("ООО «Белмебельторг»", "ООО «Белмебeльторг»", "Белмебельторг"):
        got = look(name, book=[*BOOK, FAKE])
        assert got.cp is None and {c.id for c in got.options} == {"cp_belmebeltorg", "cp_fake"}, name
    assert mixed_script("Белмебeльторг") and not mixed_script("Белмебельторг") and not mixed_script("Evolution")


def test_unp_and_iban_are_exact() -> None:
    assert look(unp="993000010").cp.id == "cp_belmebeltorg"
    assert look("Белмебельторг", "993000010").cp.id == "cp_belmebeltorg"
    assert look("ИП Ковалёв С. М.", "", KOVALEV_IBAN).cp.id == "cp_kovalev"
    assert look("", "993000023", KOVALEV_IBAN).cp.id == "cp_kovalev"


@pytest.mark.security
@pytest.mark.parametrize(
    ("payee", "unp", "iban", "problem"),
    [
        ("ООО «Белмебельторг»", "993000010", STRANGE_IBAN, "iban_changed"),  # знакомый, счёт другой
        ("ООО «Белмебельторг»", "", STRANGE_IBAN, "iban_changed"),
        ("", "993000010", STRANGE_IBAN, "iban_changed"),
        ("Савицкий", "", STRANGE_IBAN, "iban_changed"),  # и у однофамильцев
        ("Кавалёв", "", STRANGE_IBAN, "iban_changed"),  # и у имени с опечаткой
        ("Ковалёв", "991111111", "", "unp_differs"),
        ("ИП Ковалёв С. М.", "993000010", KOVALEV_IBAN, "unp_iban"),
        ("ЧУП «Стеклодекор»", "", KOVALEV_IBAN, "name_requisites"),
        ("ООО «Ромашка»", "993000010", "", "name_requisites"),
        ("ООО «Ромашка»", "", STRANGE_IBAN, "not_in_book"),
        ("ООО «Ромашка»", "991111111", "", "not_in_book"),
    ],
)
def test_requisites_that_argue_with_the_directory_are_a_doubt(payee, unp, iban, problem) -> None:
    got = look(payee, unp, iban)
    assert got.problem == problem and not got.options


def test_two_accounts_of_one_payee_are_a_question_without_the_account() -> None:
    second = BOOK[0].model_copy(update={"id": "cp_second_account", "iban": STRANGE_IBAN})
    book = [*BOOK, second]
    assert {c.id for c in look("", BOOK[0].unp, book=book).options} == {BOOK[0].id, "cp_second_account"}
    assert look("", BOOK[0].unp, STRANGE_IBAN, book=book).cp.id == "cp_second_account"


def test_fits_checks_every_word() -> None:
    kovalev = next(c for c in BOOK if c.id == "cp_kovalev")
    assert fits("Ковалёв Сергей", kovalev) and fits("С. М. Ковалёв", kovalev)
    assert not fits("Ковалёв Пётр", kovalev) and not fits("", kovalev) and not fits("С. М.", kovalev)
