def test_op_input_accepts_belarusian_dates():
    from apps.agent.tools.ops.transactions import SearchTransactionsInput

    args = SearchTransactionsInput(date_from="1.10.2026", date_to="31.10.2026", query="27.11.2026")
    assert args.date_from.isoformat() == "2026-10-01" and args.date_to.isoformat() == "2026-10-31"
    assert args.query == "27.11.2026"  # в текстовом поле дата остаётся текстом
