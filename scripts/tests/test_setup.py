"""scripts/setup.py: разбор версий и режим --check без побочных эффектов."""

from __future__ import annotations

from scripts import setup as hw_setup


def test_parse_version():
    assert hw_setup.parse_version("v22.11.0") == (22, 11, 0)
    assert hw_setup.parse_version("Python 3.12.10") == (3, 12, 10)
    assert hw_setup.parse_version("26.1") == (26, 1)
    assert hw_setup.parse_version("") == ()


def test_check_mode_changes_nothing(capsys):
    root = hw_setup.ROOT
    before = sorted(p.name for p in root.iterdir())
    code = hw_setup.main(["--check"])
    out = capsys.readouterr().out
    assert out.strip().splitlines()[-1] in ("SETUP=OK", "SETUP=FAIL")
    assert code in (0, 1)
    assert sorted(p.name for p in root.iterdir()) == before  # ничего не создано и не удалено
    assert "Ставлю" not in out  # ничего не устанавливалось
