"""Проверка выгрузки журнала помощника со стороны (docs/15, раздел 3, пункт 7) — без кода проекта.

У каждой записи журнала есть номер `seq`, отпечаток предыдущей `prev_hash` и свой `hash`:
SHA-256 от строки «<отпечаток предыдущей или genesis>\\n<запись в едином виде>», где единый вид — JSON записи без
поля `hash`, ключи по порядку, без пробелов; отпечаток пишется шестнадцатеричной строкой группами по восемь знаков
через дефис. Сверка с якорем (последний отпечаток, число записей, время) ловит пересчёт всей цепочки.

    py scripts/verify_journal.py data/agent/journal.jsonl
    py scripts/verify_journal.py выгрузка.jsonl --anchor data/anchors/journal-anchors.jsonl

Код возврата: 0 — цепочка цела; 1 — нарушена (номер записи и что с ней); 2 — файл не прочитан.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def chain_hash(prev: str | None, record: dict) -> str:
    data = {k: v for k, v in record.items() if k != "hash"}
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(f"{prev or 'genesis'}\n{text}".encode()).hexdigest()
    return "-".join(digest[i : i + 8] for i in range(0, 64, 8))


def check(records: list[dict], anchor: dict | None) -> tuple[bool, str]:
    prev = None
    expected = 1
    seen: dict[int, str] = {}
    for record in sorted(records, key=lambda r: r.get("seq") or 0):
        seq = record.get("seq")
        if not isinstance(seq, int):
            return False, "запись без номера: выгрузка не из журнала с цепочкой"
        if seq in seen:
            return False, f"нарушено на записи № {seq}: вставлена (номер повторяется)"
        if seq > expected:
            return False, f"нарушено на записи № {expected}: удалена"
        if chain_hash(record.get("prev_hash"), record) != record.get("hash"):
            return False, f"нарушено на записи № {seq}: изменена после создания"
        if record.get("prev_hash") != prev:
            return False, f"нарушено на записи № {seq}: не та ссылка на предыдущую (вставка или перестановка)"
        seen[seq] = record["hash"]
        prev = record["hash"]
        expected = seq + 1
    if anchor:
        if seen.get(anchor["seq"]) != anchor["hash"] or len(seen) < anchor["count"]:
            return False, f"нарушено на записи № {anchor['seq']}: не сходится с якорем от {anchor['at']}"
        return True, f"{len(seen)} записей, цепочка цела, сходится с якорем от {anchor['at']}"
    return True, f"{len(seen)} записей, цепочка цела (якорь не указан)"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Проверка цепочки отпечатков в выгрузке журнала")
    parser.add_argument("export", type=Path, help="выгрузка журнала JSONL")
    parser.add_argument("--anchor", type=Path, default=None, help="файл якорей JSONL: берётся последний")
    args = parser.parse_args(argv)
    try:
        lines = args.export.read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
        anchor = None
        if args.anchor is not None:
            rows = [line for line in args.anchor.read_text(encoding="utf-8").splitlines() if line.strip()]
            anchor = json.loads(rows[-1]) if rows else None
    except (OSError, ValueError) as exc:
        print(f"не прочитан файл: {exc}")
        return 2
    ok, line = check(records, anchor)
    print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
