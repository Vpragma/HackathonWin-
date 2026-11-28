"""scripts/progress.py: счёт пунктов только в разделах «Этап»."""

from __future__ import annotations

import re

from scripts import progress

SAMPLE = """# Очередь

- [ ] шапка: не считается

## Этап 0. Каркас

- [ ] 0.1 Первый открытый
      продолжение строки
- [x] 0.2 Закрыт
- [X] 0.3 Закрыт заглавной
- [!] 0.4 Ждёт человека

## Этап 1. Путь

**Подраздел**

- [ ] 1.1 Второй открытый
- [x] 1.2 Закрыт

## Запас

- [ ] не считается
"""


def test_counts_only_stage_sections(tmp_path, capsys):
    f = tmp_path / "BACKLOG.md"
    f.write_text(SAMPLE, encoding="utf-8")
    assert progress.main(["--file", str(f)]) == 0
    out = capsys.readouterr().out
    assert "PROGRESS OPEN=2 BLOCKED=1 DONE=3" in out
    assert "NEXT: 0.1 Первый открытый" in out
    assert "Этап 0. Каркас: открыто 1, нужен человек 1, закрыто 2" in out


def test_quiet_and_nothing_open(tmp_path, capsys):
    f = tmp_path / "BACKLOG.md"
    f.write_text("## Этап 0. Каркас\n\n- [x] 0.1 Готово\n", encoding="utf-8")
    assert progress.main(["--file", str(f), "--quiet"]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out == ["PROGRESS OPEN=0 BLOCKED=0 DONE=1", "NEXT: открытых пунктов нет"]


def test_real_backlog_matches_naive_count(capsys):
    text = progress.BACKLOG.read_text(encoding="utf-8")
    in_stage = False
    naive = 0
    for line in text.splitlines():
        if line.startswith("## "):
            in_stage = line.startswith("## Этап")
        elif in_stage and re.match(r"^\s*- \[ \]", line):
            naive += 1
    assert progress.main([]) == 0
    out = capsys.readouterr().out
    assert f"PROGRESS OPEN={naive} " in out


def test_missing_file(tmp_path, capsys):
    assert progress.main(["--file", str(tmp_path / "nope.md")]) == 2
    assert "PROGRESS OPEN=?" in capsys.readouterr().out
