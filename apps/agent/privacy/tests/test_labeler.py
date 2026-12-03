import re

from apps.agent.privacy.labeler import Labeler, name_keywords, normalize, scrub, user_label
from apps.common.journal import IBAN_BY_PATTERN, UNP_PATTERN

IBAN = "BY20OLMP31350000001000000933"
UNP = "190123456"


def test_same_value_same_label():
    lab = Labeler()
    a = lab.register_counterparty("ООО «Белмебельторг»", UNP, IBAN)
    b = lab.label("counterparty", "ооо «белмебельторг»")
    assert a == b == "[КОНТРАГЕНТ_1]"
    assert lab.label("counterparty", "ИП Ковалёв Сергей Петрович") == "[КОНТРАГЕНТ_2]"


def test_mask_and_unmask_round_trip():
    lab = Labeler()
    lab.register_counterparty("ООО «Белмебельторг»", UNP, IBAN)
    text = f"Платёж ООО «Белмебельторг», УНП {UNP}, счёт {IBAN}"
    masked = lab.mask_text(text)
    assert "Белмебельторг" not in masked
    assert UNP not in masked and IBAN not in masked
    assert lab.unmask_text(masked) == text


def test_declined_names_in_user_text_are_masked():
    lab = Labeler()
    lab.register_counterparty("ИП Ковалёв Сергей Петрович")
    lab.register_counterparty("ООО «Белмебельторг»")
    for phrase in ("Заплати Ковалёву 800 за аренду", "заплати ковалеву 800", "Оплати счёт от Белмебельторга"):
        masked = lab.mask_text(phrase)
        assert "оваль" not in normalize(masked) and "белмебель" not in normalize(masked), masked
    assert lab.mask_text("Заплати Ковалёву 800 за аренду") == "Заплати [КОНТРАГЕНТ_1] 800 за аренду"


def test_unknown_iban_and_unp_masked_without_registration():
    lab = Labeler()
    masked = lab.mask_text(f"УНП {UNP}, IBAN BY20 OLMP 3135 0000 0010 0000 0933")
    assert not re.search(UNP_PATTERN, masked)
    assert "OLMP" not in masked
    assert "[УНП_1]" in masked and "[СЧЁТ_1]" in masked


def test_amounts_dates_and_ids_survive():
    lab = Labeler()
    text = "Сумма 123456789.00 BYN, документ doc_123456789, дата 20.11.2026, счёт № 418"
    assert lab.mask_text(text) == text


def test_invisible_characters_are_removed():
    lab = Labeler()
    lab.register_counterparty("ООО «Белмебельторг»")
    assert "Белмебельторг" not in lab.mask_text("Белмебель\u200bторгу")


def test_name_keywords():
    assert name_keywords("ООО «Белмебельторг»") == ["Белмебельторг"]
    assert name_keywords("ИП Ковалёв С.П.") == ["Ковалёв"]


def test_mask_obj_recurses():
    lab = Labeler()
    lab.register_counterparty("ООО «Белмебельторг»", UNP, IBAN)
    obj = {"name": "ООО «Белмебельторг»", "list": [IBAN, {"unp": UNP}], "amount": "800.00"}
    masked = lab.mask_obj(obj)
    assert masked == {"name": "[КОНТРАГЕНТ_1]", "list": ["[СЧЁТ_1]", {"unp": "[УНП_1]"}], "amount": "800.00"}
    assert lab.unmask_obj(masked) == obj


def test_scrub_without_labeler_catches_patterns():
    out = scrub({"iban": IBAN, "text": f"УНП {UNP}"})
    assert not re.search(IBAN_BY_PATTERN, str(out))
    assert not re.search(UNP_PATTERN, str(out))


def test_user_label_is_stable_and_opaque():
    assert user_label("cl_1") == user_label("cl_1")
    assert user_label("cl_1") != user_label("cl_2")
    assert "cl_1" not in user_label("cl_1")


def test_genitive_adjectival_surname_and_client():
    lab = Labeler()
    lab.label("client", "ИП Савицкая Алина Викторовна")
    assert "Савицк" not in lab.mask_text("Выписка для ИП Савицкой за ноябрь")


def test_iban_any_separator_and_case_is_one_label():
    lab = Labeler()
    a = lab.mask_text("BY91XUCB30130000000000000005")
    b = lab.mask_text("BY91\u00a0XUCB\u00a03013\u00a00000\u00a00000\u00a00000\u00a00005")
    c = lab.mask_text("by91xucb30130000000000000005")
    d = lab.mask_text("BY91-XUCB-3013-0000-0000-0000-0005")
    assert a == b == c == d == "[СЧЁТ_1]"


def test_unp_glued_and_grouped():
    lab = Labeler()
    assert "993000023" not in lab.mask_text("УНП993000023")
    assert "993 000 023" not in lab.mask_text("УНП: 993 000 023")


def test_phones_cards_email_passport_and_unknown_person():
    lab = Labeler()
    text = (
        "Позвони +375 29 123-45-67 или 80291234567, карта 4255 1900 1234 5678, почта info@belmebeltorg.example, "
        "паспорт MP1234567, директор Петров Иван Иванович"
    )
    masked = lab.mask_text(text)
    for leaked in ("123-45-67", "80291234567", "4255", "belmebeltorg", "MP1234567", "Петров"):
        assert leaked not in masked, leaked


def test_typo_homoglyph_and_hyphen_break():
    lab = Labeler()
    lab.register_counterparty("ИП Ковалёв Сергей Михайлович")
    lab.register_counterparty("ООО «Белмебельторг»")
    assert "авалёв" not in lab.mask_text("Кавалёву 800 за аренду")
    assert "валёв" not in lab.mask_text("Kовалёв выставил счёт")  # латинская K
    assert "торг" not in lab.mask_text("Белмебель-\nторг прислал акт")


def test_amounts_and_dates_still_survive_new_patterns():
    lab = Labeler()
    text = "Сумма 1 250,00 BYN, 20.11.2026, № 418, остаток 4870.40"
    assert lab.mask_text(text) == text


def test_known_label_without_brackets_is_unmasked() -> None:
    # GigaChat пишет метку без скобок («КОНТРАГЕНТ_1») — поиск шёл по самой метке (отчёт 03.12, № 092–095)
    lab = Labeler()
    cp = lab.label("counterparty", "ООО Бета")
    acc = lab.label("iban", "BY20UCHB30120000000018273645")
    assert lab.unmask_text(f"Найди {cp.strip('[]')}") == "Найди ООО Бета"
    assert lab.unmask_text(acc.strip("[]").replace("Ё", "Е")) == "BY20UCHB30120000000018273645"
    assert lab.unmask_text("КОНТРАГЕНТ_9") == "КОНТРАГЕНТ_9"  # незнакомая метка — как есть
    assert lab.unmask_text(f"ЗА{cp.strip('[]')}Х") == f"ЗА{cp.strip('[]')}Х"  # часть слова — не метка
