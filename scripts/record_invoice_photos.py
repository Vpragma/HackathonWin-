"""Записать ответы модели для снимков из демо-набора: demo/invoices/recorded/<sha256>.json (docs/14, раздел 1).

Снимок счёта читает модель, которая видит картинки. Чтобы показ шёл без ключа и без сети, ответы на два демо-снимка
записываются один раз и дальше читаются по хэшу файла — с пометкой «ответ из записи от такой-то даты».

    .venv/Scripts/python.exe scripts/record_invoice_photos.py            → записать, если записи ещё нет
    .venv/Scripts/python.exe scripts/record_invoice_photos.py --again    → перезаписать

Ключ берётся из настроек (.env) и никуда не печатается. Расход — в общем пределе (work/ASSISTANT-QUALITY.md).
"""

from __future__ import annotations

import asyncio
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.agent.invoices import vision  # noqa: E402
from apps.agent.llm.budget import cost_usd  # noqa: E402
from apps.common.settings import get_settings  # noqa: E402

PHOTOS = [("02-schet-steklodekor-foto.jpg", "image/jpeg"), ("05-ne-schet.jpg", "image/jpeg")]


async def main(again: bool) -> int:
    settings = get_settings()
    key = settings.claude_api_key.get_secret_value() if settings.claude_api_key else None
    if not key:
        print("ключа нет: записать ответы модели нельзя")
        return 1
    import anthropic

    client = anthropic.AsyncAnthropic(api_key=key)
    model = settings.llm_model
    total = Decimal("0")
    for name, mime in PHOTOS:
        data = (ROOT / "demo" / "invoices" / name).read_bytes()
        if vision.recorded(data) is not None and not again:
            print(f"{name}: запись уже есть")
            continue
        payload = await vision.read_live(client, model, data, mime)
        usage = payload.pop("_usage", {})
        cost = cost_usd(model, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)))
        total += cost
        vision.save_record(data, payload, model)
        fields = sorted((payload.get("fields") or {}).keys())
        invoice = "да" if payload.get("is_invoice") else "нет"
        print(f"{name}: счёт — {invoice}; поля: {', '.join(fields)}; {cost:.4f} USD")
    print(f"расход: {total:.4f} USD")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main("--again" in sys.argv)))
