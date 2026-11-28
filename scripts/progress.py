"""Сколько пунктов очереди открыто, закрыто и ждут человека.

Считает отметки «- [ ]», «- [x]» и «- [!]» только в разделах «## Этап …» файла work/BACKLOG.md
(раздел «Запас» и шапка не считаются). Работает на системном Python, без зависимостей.

    py scripts/progress.py            # по этапам, итоговая строка и первый открытый пункт
    py scripts/progress.py --quiet    # только итоговая строка и первый открытый пункт

Итоговая строка: PROGRESS OPEN=<n> BLOCKED=<n> DONE=<n>
"""

from __future__ import annotations

import argparse
import contextlib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKLOG = ROOT / "work" / "BACKLOG.md"

STAGE_RE = re.compile(r"^##\s+Этап\b")
SECTION_RE = re.compile(r"^#{1,2}\s")
ITEM_RE = re.compile(r"^\s*[-*]\s+\[([ xX!])\]\s*(.*)$")


@dataclass
class Stage:
    title: str
    open: int = 0
    blocked: int = 0
    done: int = 0
    open_items: list[str] = field(default_factory=list)


def parse(text: str) -> list[Stage]:
    stages: list[Stage] = []
    current: Stage | None = None
    for line in text.splitlines():
        if SECTION_RE.match(line):
            current = Stage(line.lstrip("#").strip()) if STAGE_RE.match(line) else None
            if current is not None:
                stages.append(current)
            continue
        if current is None:
            continue
        match = ITEM_RE.match(line)
        if not match:
            continue
        mark, body = match.group(1), match.group(2).strip()
        if mark == " ":
            current.open += 1
            current.open_items.append(body)
        elif mark == "!":
            current.blocked += 1
        else:
            current.done += 1
    return stages


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError, OSError):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Счёт пунктов этапов в work/BACKLOG.md")
    parser.add_argument("--quiet", action="store_true", help="только итоговая строка и первый открытый пункт")
    parser.add_argument("--file", type=Path, default=BACKLOG, help="другой файл очереди (для тестов)")
    args = parser.parse_args(argv)

    try:
        text = args.file.read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"Не удалось прочитать {args.file}: {exc}")
        print("PROGRESS OPEN=? BLOCKED=? DONE=?")
        return 2

    stages = parse(text)
    total_open = sum(s.open for s in stages)
    total_blocked = sum(s.blocked for s in stages)
    total_done = sum(s.done for s in stages)

    if not args.quiet:
        for stage in stages:
            print(f"{stage.title}: открыто {stage.open}, нужен человек {stage.blocked}, закрыто {stage.done}")
    print(f"PROGRESS OPEN={total_open} BLOCKED={total_blocked} DONE={total_done}")
    first = next(((s, s.open_items[0]) for s in stages if s.open_items), None)
    if first is None:
        print("NEXT: открытых пунктов нет")
    else:
        stage, item = first
        print(f"NEXT: {item}  ({stage.title})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
