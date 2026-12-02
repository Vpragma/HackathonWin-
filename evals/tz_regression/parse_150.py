"""Отчёт команды «150 проверок» (work/human/2026-12-02-1134-regression-150.html) → набор регрессии в JSON.

Из каждой проверки берётся: номер, группа, фраза, оценка команды, ответы «было» и «стало», что изменилось в банке.
Запуск: py evals/tz_regression/parse_150.py → evals/tz_regression/team150.json
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "work" / "human" / "2026-12-02-1134-regression-150.html"
OUT = Path(__file__).with_name("team150.json")

ITEM = re.compile(r'<details id="q(\d+)" data-v="(\w+)">(.*?)</details>', re.S)
GROUP = re.compile(r"<h3>(.*?)</h3>", re.S)
SUMMARY = re.compile(r"<summary>.*?<b[^>]*>(.*?)</b>\s*(.*?)</summary>", re.S)
PARA = re.compile(r"<p(?: class=\"(\w+)\")?>(.*?)</p>", re.S)


def text(raw: str) -> str:
    raw = re.sub(r"<br\s*/?>", "\n", raw)
    return html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()


def main() -> None:
    page = SRC.read_text(encoding="utf-8")
    marks = [(m.start(), text(m.group(1))) for m in GROUP.finditer(page)]
    items = []
    for m in ITEM.finditer(page):
        group = next((g for at, g in reversed(marks) if at < m.start()), "")
        body = m.group(3)
        s = SUMMARY.search(body)
        row = {"id": f"q{m.group(1)}", "group": group, "verdict": m.group(2), "label": text(s.group(1)) if s else "",
               "phrase": text(s.group(2)) if s else "", "note": "", "before": "", "after": "", "bank": ""}  # fmt: skip
        for cls, raw in PARA.findall(body[s.end() if s else 0 :]):
            t = text(raw)
            if cls == "muted":
                row["note"] = t
            elif t.startswith("Ответ в прежнем ZIP."):
                row["before"] = t.removeprefix("Ответ в прежнем ZIP.").strip()
            elif t.startswith("Ответ в новом ZIP."):
                row["after"] = t.removeprefix("Ответ в новом ZIP.").strip()
            elif t.startswith("Банк."):
                row["bank"] = t.removeprefix("Банк.").strip()
        items.append(row)
    OUT.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(items), "проверок →", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
