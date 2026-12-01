"""Выбор получателя среди похожих (docs/13, раздел 2; находки корпуса 29.11: «стройдрев», «савицкому олегу»,
«кавалеву», «интернет» — «Эволюшн Интерьер»)."""

from apps.agent.tools.payee_match import refine, strength, to_cyrillic
from apps.common.bank import Counterparty, CounterpartyMatch


def cp(cid: str, name: str, short: str, score: float = 0.95, by: str = "name") -> CounterpartyMatch:
    return CounterpartyMatch(
        counterparty=Counterparty(
            id=cid,
            name=name,
            unp="993000010",
            iban="BY44XYAS30120000000000000004",
            bic="XYASBY2X",
            bank_name="Банк",
            kind="legal",
        ),
        score=score,
        matched_by=by,  # type: ignore[arg-type]
    )


STROYDREV = cp("cp_stroydrev", "ООО «Стройдрев»", "Стройдрев", 1.0)
STROYDREVPROM = cp("cp_stroydrevprom", "ООО «СтройДревПром»", "СтройДревПром", 0.954)
SAV_A = cp("cp_savitsky_a", "ИП Савицкий Алексей Петрович", "Савицкий А. П.")
SAV_O = cp("cp_savitsky_o", "ИП Савицкий Олег Петрович", "Савицкий О. П.")
EVOLUTION = cp("cp_evolution", "ООО «Эволюшн Интерьер»", "Эволюшн Интерьер", 0.944)
KOVALEV = cp("cp_kovalev", "ИП Ковалёв Сергей Михайлович", "Ковалёв С. М.", 0.98)


def ids(ms: list[CounterpartyMatch]) -> list[str]:
    return [m.counterparty.id for m in ms]


def test_lookalike_names_next_to_exact_match_are_a_question() -> None:
    """Защита от двойников (сценарии Q-01, X-D07): рядом с точным совпадением есть более длинное название с тем же
    началом или отличное одной буквой — код не выбирает сам, остаются оба, и человек выбирает из вариантов."""
    assert set(ids(refine([STROYDREV, STROYDREVPROM], "стройдрев"))) == {"cp_stroydrev", "cp_stroydrevprom"}
    assert set(ids(refine([STROYDREV, STROYDREVPROM], "Стройдреву"))) == {"cp_stroydrev", "cp_stroydrevprom"}
    # а «стройдревпрому» — однозначно СтройДревПром: Стройдрев короче и не похож на всё слово
    assert ids(refine([STROYDREVPROM, STROYDREV], "стройдревпрому")) == ["cp_stroydrevprom"]
    double = cp("cp_double", "ООО «Белмебeльторг»", "Белмебeльторг")  # вторая «e» латинская
    genuine = cp("cp_belmebeltorg", "ООО «Белмебельторг»", "Белмебельторг")
    assert set(ids(refine([genuine, double], "Белмебельторгу"))) == {"cp_belmebeltorg", "cp_double"}


def test_other_words_pick_one_of_namesakes() -> None:
    assert ids(refine([SAV_A, SAV_O], "Савицкий", "заплати савицкому олегу 150 за доставку")) == ["cp_savitsky_o"]
    assert ids(refine([SAV_A, SAV_O], "Савицкому", "переведи 300 алексею савицкому за сборку")) == ["cp_savitsky_a"]
    # без имени — настоящая неясность: остаются оба
    assert set(ids(refine([SAV_A, SAV_O], "савицкому", "заплати савицкому 150"))) == {"cp_savitsky_a", "cp_savitsky_o"}


def test_prefix_only_lookalike_is_not_a_payee() -> None:
    assert refine([EVOLUTION], "интернет") == []
    assert strength("белмебель", cp("cp_belmebeltorg", "ООО «Белмебельторг»", "Белмебельторг")) == 2


def test_typo_and_translit() -> None:
    assert strength("кавалеву", KOVALEV) == 2
    assert to_cyrillic("kovalevu") == "ковалеву"
    assert ids(refine([KOVALEV], to_cyrillic("kovalevu"))) == ["cp_kovalev"]


def test_unp_match_is_exact() -> None:
    by_unp = cp("cp_kovalev", "ИП Ковалёв Сергей Михайлович", "Ковалёв С. М.", 1.0, "unp")
    assert ids(refine([by_unp], "993000023")) == ["cp_kovalev"]


def test_short_name_in_another_case_is_the_same_payee() -> None:
    """«Бете», «Тете» — это «Бета» и «Тета»: у слова из четырёх букв основа — три, и раньше модель на «переведи
    Бете 300» получала «не нашёл контрагента» (круг банка из ТЗ на настоящей модели, 01.12). Другое слово с тем же
    началом — нет."""
    beta = cp("cp_beta", "ООО Бета", "Бета", 0.99)
    teta = cp("cp_teta", "ООО Тета", "Тета", 0.99)
    beton = cp("cp_beton", "ООО «Бетон»", "Бетон", 0.9)
    assert strength("Бете", beta) == 3 and strength("бету", beta) == 3 and strength("Тете", teta) == 3
    assert ids(refine([beta], "Бете")) == ["cp_beta"]
    assert strength("Бете", beton) < 3 and strength("Бете", teta) < 3
    assert refine([beton], "Бете") == []
