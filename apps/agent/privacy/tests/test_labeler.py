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
    assert "Белмебельторг" not in lab.mask_text("Белмебель​торгу")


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
