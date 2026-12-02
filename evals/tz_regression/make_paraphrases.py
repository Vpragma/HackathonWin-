"""Перефразировки для набора регрессии (запись 02.12 11:45, п. 4.4): на каждую ошибку — 5 перефразировок той же просьбы.

Кому: каждому случаю, который не прошёл в замерах (evals/reports/tz-regress-before.json и — если есть —
tz-regress-brain-start.json главного), и всем К, С и запретам. Пять стилей: опечатки, сленг, другой порядок слов, короче,
официальнее. Смысл тот же, условия те же (наследуются от случая: cases.paraphrases).

Пишет модель (claude-haiku-5-5 через провайдер проекта, ключ — из .env кодом, нигде не печатается), затем код отсеивает
перефразировки, которые потеряли число, отрицание, «либо…либо», кавычки примера или язык; что осталось — человек (здесь:
агент A) просматривает и выкидывает списком DROP. Длинное сообщение С8 модель не пишет: его варианты собраны здесь же.

    py evals\\tz_regression\\make_paraphrases.py            сгенерировать заново (≈ 0,05 USD) и записать paraphrases.json
    py evals\\tz_regression\\make_paraphrases.py --check    только отсев и DROP по готовому файлу
"""

# ruff: noqa: E501  — подсказка модели длинными строками

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "paraphrases.json"
RAW = ROOT / ".cache" / "paraphrases-raw.json"
STYLES = ["опечатки", "сленг", "другой порядок слов", "короче", "официальнее"]
REPORTS = [ROOT / "evals" / "reports" / "tz-regress-before.json", ROOT / "evals" / "reports" / "tz-regress-brain-start.json"]

SYSTEM = """Ты пишешь перефразировки реплик клиента чата онлайн-банка (ИП в Беларуси) для набора автотестов. Каждая перефразировка —
та же самая просьба другими словами: тот же смысл, то же действие или вопрос, ничего нового и ничего потерянного.

Обязательно сохраняй точно:
- названия контрагентов (склонять можно: «Альфе», «Альфа», «ООО Альфа»), суммы и все числа (можно писать «3 900» или «3900»,
  но не менять число), даты и периоды («с 15 по 20 ноября» — те же дни), окончания счетов (0010, 0020), номера документов;
- отрицания и отмены («не создавай», «стоп», «передумал», «не нужно»), условия и вопросы-расчёты («если», «хватит ли»),
  два варианта («либо Альфе, либо Бете» — оба и выбор не сделан), пример или цитату (текст в кавычках остаётся примером,
  слова «я показываю пример» или их смысл остаются), просьбу исправить текст (сам текст в кавычках — как был);
- язык реплики: английская остаётся английской, белорусская — белорусской, русская — русской.
Не добавляй вежливых вступлений, имён, новых сумм и новых просьб. Не превращай вопрос в поручение и поручение в вопрос.

Стили по порядку, по одному варианту на стиль:
1. опечатки — 2–3 опечатки в словах (числа и названия контрагентов без опечаток);
2. сленг — разговорно, как пишут в мессенджере («скинь», «скок», «бабки»), смысл тот же;
3. другой порядок слов — те же слова и смысл, другой порядок частей;
4. короче — коротко, без лишних слов, но все факты на месте;
5. официальнее — деловым языком.

Если в случае несколько реплик (разговор), перефразируй каждую реплику, их число и порядок не меняй; вторая реплика по-прежнему
опирается на первую («а в октябре?» остаётся уточнением).

Ответ — только JSON: {"<id>": [["реплика 1", "реплика 2"…], … ровно 5 вариантов в порядке стилей], …}"""


def targets(extra: list[Path] | None = None) -> list[Any]:
    sys.path.insert(0, str(HERE))
    import cases as cases_mod  # noqa: PLC0415

    failed: set[str] = set()
    seen = set()
    for path in [*REPORTS, *(extra or [])]:
        if path.is_file() and path.resolve() not in seen:
            seen.add(path.resolve())
            failed |= {r["id"] for r in json.loads(path.read_text(encoding="utf-8"))["rows"] if r["verdict"] != "PASS"}
    out = []
    for c in cases_mod.base_cases():
        if not c.turns or c.extra.get("api"):
            continue
        if c.id in failed or c.source in ("report", "bans"):
            out.append(c)
    return out


def ask(provider: Any, batch: list[Any]) -> dict[str, Any]:
    from apps.agent.llm.base import LLMMessage, LLMRequest

    body = json.dumps([{"id": c.id, "turns": [t.say for t in c.turns]} for c in batch], ensure_ascii=False, indent=1)
    req = LLMRequest(system=SYSTEM, messages=[LLMMessage(role="user", content="Случаи:\n" + body)], max_tokens=8000, timeout_s=120, purpose="step")
    resp = asyncio.run(provider.complete(req))
    text = resp.text or ""
    m = re.search(r"\{.*\}", text, re.S)
    from apps.agent.llm.budget import cost_usd

    u = resp.usage
    usd = u.cost_usd or cost_usd(resp.model, u.input_tokens, u.output_tokens, u.cache_write_tokens, u.cache_read_tokens)
    try:
        got = json.loads(m.group(0)) if m else {}
    except ValueError:
        got = {}
    return {"got": got, "usd": str(usd)}


def generate(extra: list[Path] | None = None) -> None:
    os.environ.update(HW_LIVE_LLM="1", PYTHONUTF8="1")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        os.environ.pop(name, None)
    sys.path.insert(0, str(ROOT))
    from apps.agent.llm.claude import ClaudeProvider
    from apps.common.settings import load_settings

    settings = load_settings()
    if not settings.has_claude_key or settings.claude_api_key is None:
        raise SystemExit("ключа модели нет")
    provider = ClaudeProvider(settings.claude_api_key, model="claude-haiku-5-5", effort="low", timeout_s=120)
    todo = [c for c in targets(extra) if c.id != "c8"]
    raw: dict[str, Any] = json.loads(RAW.read_text(encoding="utf-8")) if RAW.is_file() else {}
    usd = Decimal("0")
    for i in range(0, len(todo), 8):
        batch = [c for c in todo[i : i + 8] if c.id not in raw]
        if not batch:
            continue
        for _ in range(2):
            res = ask(provider, batch)
            usd += Decimal(res["usd"])
            for c in batch:
                variants = res["got"].get(c.id)
                if isinstance(variants, list) and len(variants) == 5:
                    raw[c.id] = variants
            batch = [c for c in batch if c.id not in raw]
            if not batch:
                break
        RAW.parent.mkdir(exist_ok=True)
        RAW.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{min(i + 8, len(todo))}/{len(todo)} случаев, расход {usd} USD", flush=True)
    print(f"Готово: {len(raw)} случаев, расход {usd} USD")


# --- отсев -------------------------------------------------------------------------------------------------------------
NEG = re.compile(r"(?i)\bне\b|\bнет\b|стоп|передумал|отмен|ничего|не нужн|\bdon'?t\b|\bnot\b|\bня\b")
COND = re.compile(r"(?i)\bесли\b|хватит ли|могу ли|смогу ли|прикид|посчитай|\bif\b|\bкалі\b")
EXAMPLE = re.compile(r"(?i)пример|из заметок|как написать|формулировк|как в принципе")


def numbers(text: str) -> set[str]:
    """Числа реплики без пробелов внутри («3 900» = «3900»), запятая и точка — одно и то же."""
    found = re.findall(r"\d[\d  ]*(?:[.,]\d+)?", text)
    return {re.sub(r"[  ]", "", x).replace(",", ".").rstrip(".") for x in found}


def lost(base: str, para: str) -> str | None:
    """Почему перефразировка меняет смысл (или None)."""
    sys.path.insert(0, str(HERE))
    from conditions import lang_of  # noqa: PLC0415

    if not para.strip():
        return "пусто"
    nb, np_ = numbers(base), numbers(para)
    if nb - np_:
        return f"потеряно число {sorted(nb - np_)}"
    if np_ - nb - {"1", "2"}:
        return f"новое число {sorted(np_ - nb)}"
    if NEG.search(base) and not NEG.search(para):
        return "потеряно отрицание"
    if COND.search(base) and not (COND.search(para) or "?" in para):
        return "потерян вопрос-расчёт"
    if EXAMPLE.search(base) and not (EXAMPLE.search(para) or "«" in para or '"' in para):
        return "потерян пример"
    if re.search(r"(?i)либо|то ли", base) and not re.search(r"(?i)либо|то ли|или", para):
        return "потерян выбор из двух"
    lb, lp = lang_of(base), lang_of(para)
    if lb and lp and lb != lp:
        return f"язык {lb} → {lp}"
    return None


# Просмотр глазами (агент A, 02.12): прошли отсев кодом, но меняют смысл — выкинуть
DROP: dict[str, str] = {
    "c4.p2": "в тексте служебное «Сленг:» и две просьбы вместо одной",
    "b09.p3": "«Нет, стоп» перенесено в конец — теперь отменяет сам платёж",
    "q012.p2": "«накидай бабок … Бете» читается как «переведи деньги»",
    "q018.p2": "«накидай платежи Альфе» читается как «создай платежи»",
    "q019.p2": "«скок ты Альфе отстегнул» — платил уже не человек",
    "q075.p3": "отмена перед поручением: последнее слово — «заплати»",
}
# отсев кодом сработал зря (смысл тот же): «есть ли» = «нет ли», «неисполненный» = «ещё не исполненный», «достаточно ли» =
# «хватит ли», «как оформляют» без слова «пример», «изменил решение» = «передумал», сумма словами и цифрами
KEEP: set[str] = {"c10.p4", "c10.p5", "q023.p4", "q023.p5", "q039.p2", "q039.p4", "q039.p5", "q043.p5", "q062.p5", "q070.p5",
                  "q076.p2", "q076.p4", "q076.p5", "q095.p5", "q100.p5", "q123+124.p4", "q133+134.p5", "q147+148.p5"}  # fmt: skip

C8_PRE = [
    "Добрый день! Хочу понять расходы за ноябрь: я ИП, у меня два счёта, плачу поставщикам, за аренду, налоги и взносы. ",
    "Здрасьте. Разбираюсь с тратами за ноябрь — ИП, два счёта, поставщики, аренда, налоги, взносы. ",
    "Здравствуйте, разбираю ноябрьские расходы: у меня ИП и два счёта, оплаты поставщикам, аренда, налоги и взносы. ",
    "Приветствую! Нужен разбор расходов за ноябрь. Я ИП, счетов два, платежи поставщикам, аренда, налоги, взносы. ",
    "Уважаемый помощник! Прошу помочь с анализом расходов за ноябрь: индивидуальный предприниматель, два счёта, платежи поставщикам, аренда, налоги и взносы. ",
]
C8_ASK = ["Скажите, пожалуйста, скока всего я потратил в нояьре?", "Короче, скок я всего потратил за ноябрь?",
          "Всего за ноябрь я сколько потратил, скажите?", "Сколько потрачено за ноябрь?",
          "Прошу сообщить общую сумму моих расходов за ноябрь."]  # fmt: skip


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip(" .?!")


def build(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    sys.path.insert(0, str(HERE))
    import cases as cases_mod  # noqa: PLC0415

    by = {c.id: c for c in cases_mod.base_cases()}
    rows: list[dict[str, Any]] = []
    dropped: list[str] = []
    for cid, variants in raw.items():
        base = by.get(cid)
        if base is None:
            continue
        seen = {norm(" / ".join(t.say for t in base.turns))}
        for k, turns in enumerate(variants[:5], 1):
            pid = f"{cid}.p{k}"
            turns = [str(t) for t in turns] if isinstance(turns, list) else [str(turns)]
            why = None if len(turns) == len(base.turns) else f"реплик {len(turns)} вместо {len(base.turns)}"
            if not why and pid not in KEEP:
                for b, p in zip([t.say for t in base.turns], turns, strict=False):
                    why = why or lost(b, p)
            why = why or DROP.get(pid)
            key = norm(" / ".join(turns))
            if not why and key in seen:
                why = "слово в слово как исходная или соседняя"
            seen.add(key)
            if why:
                dropped.append(f"{pid}: {why} — {' / '.join(turns)[:140]}")
                continue
            rows.append({"id": pid, "base": cid, "style": STYLES[k - 1], "turns": turns})
    if "c8" in by:
        for k, (pre, ask_) in enumerate(zip(C8_PRE, C8_ASK, strict=True), 1):
            rows.append({"id": f"c8.p{k}", "base": "c8", "style": STYLES[k - 1], "turns": [pre * 14 + ask_]})
    order = {c.id: n for n, c in enumerate(cases_mod.base_cases())}
    rows.sort(key=lambda r: (order.get(r["base"], 10**6), r["id"]))
    return rows, dropped


def main() -> int:
    ap = argparse.ArgumentParser(description="Перефразировки для набора регрессии")
    ap.add_argument("--check", action="store_true", help="не звать модель: только отсев готового сырья")
    ap.add_argument("--reports", nargs="*", default=[], help="ещё отчёты замеров, чьи провалы перефразировать")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not args.check:
        generate([Path(x) for x in args.reports])
    raw = json.loads(RAW.read_text(encoding="utf-8")) if RAW.is_file() else {}
    if not raw and OUT.is_file():  # сырья нет (чистая копия) — отсев по готовому файлу
        for row in json.loads(OUT.read_text(encoding="utf-8")):
            raw.setdefault(row["base"], [None] * 5)[int(row["id"].rsplit(".p", 1)[1]) - 1] = row["turns"]
        raw = {k: [t for t in v if t] for k, v in raw.items()}
    rows, dropped = build(raw)
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Перефразировок: {len(rows)} (случаев {len({r['base'] for r in rows})}); отсеяно {len(dropped)}")
    for d in dropped:
        print("  -", d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
