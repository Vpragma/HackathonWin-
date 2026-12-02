from scripts.tz_regress import masked_judge_input


def test_judge_gets_labels_and_original_amounts():
    prompt = "Клиент 2000000020. Повтори Бете. ООО Бета | 200000110 | BY27UCHB30121962750118273645. Сумма 45,67 BYN."
    masked = masked_judge_input(prompt)
    assert all(
        value not in masked for value in ("2000000020", "Бета", "Бете", "200000110", "BY27UCHB30121962750118273645")
    )
    assert masked.count("[КОНТРАГЕНТ_") == 2
    assert "45,67 BYN" in masked


def test_judge_gets_account_totals_and_catalogue_limits():
    from apps.common.clock import FixedClock
    from apps.mockbank_tz.store import TzBank
    from scripts.tz_regress import NOW, ROOT, sheet

    bank = TzBank(ROOT / "work/tz/data-v2", FixedClock(NOW), processing_delay_ms=0)
    data = sheet(bank, 2000000020)
    assert "2026-11, счёт …0010: 10845.00 BYN" in data
    assert "2026-11, счёт …0020: 9541.30 BYN" in data
    assert "Старт», 19.5 %, от 1000.00 BYN, до 15000.00 BYN" in data
