"""Модель-судья на ответах помощника (docs/13, раздел 4, п. 7; пункт 8.9): недорогая модель оценивает выборку
ответов живого прогона корпуса по трём вопросам — ответил ли на вопрос, нет ли лишнего, понятно ли человеку без
подготовки. Низкие оценки — в отчёт для разбора руками.

    HW_LIVE_LLM=1 .venv/Scripts/python.exe evals/judge.py evals/reports/corpus-haiku-4.json --n 60

Ключ — AGENT_CLAUDE_API_KEY из настроек (.env), явно; в вывод и отчёт не попадает. Расход печатается.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.common.settings import LLM_PRICES_USD_PER_MTOK, get_settings, is_live_llm_allowed  # noqa: E402

MODEL = "claude-haiku-5-5"
SYSTEM = (
    "Ты проверяешь ответы банковского помощника индивидуальному предпринимателю в Беларуси. Тебе дают реплику "
    "человека и ответ помощника. Оцени ответ по трём вопросам числом от 1 до 5: answered — ответил ли помощник на "
    "то, что спросили или попросили (5 — полностью); concise — нет ли лишнего: повторов, служебных слов, воды "
    "(5 — ничего лишнего); clear — поймёт ли человек без подготовки (5 — сразу понятно). Карточка документа для "
    "подписи и вопрос-уточнение с вариантами — нормальные ответы. Верни только JSON: "
    '{"answered": n, "concise": n, "clear": n, "note": "одна короткая фраза, что не так, или пусто"}'
)


def turns_of(report: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            if "say" in x and "summary" in x and x.get("summary"):
                out.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(report)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("report", type=Path)
    p.add_argument("--n", type=int, default=60)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", type=Path, default=None)
    args = p.parse_args(argv)
    if not is_live_llm_allowed():
        print("JUDGE=SKIP настоящая модель — только с HW_LIVE_LLM=1")
        return 2
    key = get_settings().claude_api_key
    if key is None or not key.get_secret_value().strip():
        print("JUDGE=SKIP ключа нет")
        return 2
    import anthropic

    client = anthropic.Anthropic(api_key=key.get_secret_value(), timeout=60, max_retries=2)
    turns = turns_of(json.loads(args.report.read_text(encoding="utf-8")))
    random.Random(args.seed).shuffle(turns)
    sample = turns[: args.n]
    price_in, price_out = LLM_PRICES_USD_PER_MTOK[MODEL]
    spent = Decimal("0")
    rows: list[dict[str, Any]] = []
    for t in sample:
        user = f"Реплика человека: {t['say']}\nОтвет помощника: {t['summary']}"
        resp = client.messages.create(
            model=MODEL, max_tokens=500, system=SYSTEM, messages=[{"role": "user", "content": user}]
        )
        spent += (Decimal(resp.usage.input_tokens) * price_in + Decimal(resp.usage.output_tokens) * price_out) / 10**6
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        try:
            grade = json.loads(text[text.index("{") : text.rindex("}") + 1])
        except ValueError:
            # ответ обрезан или с лишним текстом: оценки всё равно стоят первыми — берём их по ключам
            found = {k: re.search(rf'"{k}"\s*:\s*([1-5])', text) for k in ("answered", "concise", "clear")}
            if all(found.values()):
                grade = {k: int(m.group(1)) for k, m in found.items() if m} | {"note": "(пояснение обрезано)"}
            else:
                grade = {"answered": 0, "concise": 0, "clear": 0, "note": "судья ответил не JSON"}
        rows.append(
            {"id": f"{t.get('item', '?')}.{t.get('n', '?')}", "say": t["say"], "summary": t["summary"], **grade}
        )
    low = [r for r in rows if min(int(r.get("answered", 0)), int(r.get("concise", 0)), int(r.get("clear", 0))) <= 2]
    avg = {
        k: round(sum(int(r.get(k, 0)) for r in rows) / max(1, len(rows)), 2) for k in ("answered", "concise", "clear")
    }
    stem = args.report.stem.replace("corpus-", "")  # corpus-corpus-haiku-4 → haiku-4
    out = args.out or args.report.with_name(f"judge-{stem}.md")
    lines = [
        f"# Модель-судья ({MODEL}) на {len(rows)} ответах из `{args.report.name}`",
        "",
        f"Средние оценки (1–5): ответил — {avg['answered']}, без лишнего — {avg['concise']}, понятно — {avg['clear']}.",
        f"Низких (хоть одна оценка ≤ 2): {len(low)}. Расход: {spent.quantize(Decimal('0.0001'))} USD.",
        "",
        "## Низкие оценки — разобрать руками",
        "",
    ]
    for r in low:
        lines.append(f"- **{r['id']}** «{r['say']}» → {r['answered']}/{r['concise']}/{r['clear']}: {r.get('note', '')}")
        lines.append(f"  Ответ: {r['summary'][:300]}")
    lines += ["", "## Все оценки", "", "| № | ответил | без лишнего | понятно | заметка |", "|---|---|---|---|---|"]
    lines += [
        f"| {r['id']} | {r.get('answered')} | {r.get('concise')} | {r.get('clear')} | {r.get('note', '')} |"
        for r in rows
    ]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    cost = spent.quantize(Decimal("0.0001"))
    print(f"JUDGE=OK ответов {len(rows)}, низких {len(low)}, средние {avg}, расход {cost} USD")
    print(f"Отчёт: {out.resolve().relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
