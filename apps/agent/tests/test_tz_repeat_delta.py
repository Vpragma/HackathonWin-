"""В сумме черновика — результат вычисления по образцу банка."""
import pytest

from apps.agent.tests.tz_site import MAIN, TzSite


@pytest.mark.parametrize(("change", "expected"), [("500 больше", "2450.00"), ("25,50 меньше", "1924.50"), ("1950 меньше", None)])
def test_relative_repeat(tmp_path, change, expected):
    site = TzSite(tmp_path, HW_TZ_DATA_DIR="work/tz/data-v2")
    with site.http:
        before = {d["id"] for d in site.bank.documents[MAIN]}
        answer = site.chat(f"Повтори последний платёж Бете, но на {change}")
        created = [d for d in site.bank.documents[MAIN] if d["id"] not in before]
        if expected is None:
            assert answer["kind"] == "clarification"
            assert not created
        else:
            assert answer["kind"] == "confirmation_required", answer["summary"]
            doc, = created
            attrs = {a["enumName"]: a["value"] for a in doc["attributes"]}
            assert attrs["COMMON_COLUMNS_AMOUNT"] == expected
            assert attrs["COMMON_COLUMNS_CONTRAGENT"] == "ООО Бета"
