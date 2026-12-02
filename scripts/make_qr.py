"""QR сайта для страницы `/qr` (запись человека 02.12 11:15, блок 4): жюри наводит телефон — сайт с выбором банка.

QR рисует наш код (segno, как у стенда жюри), картинка лежит рядом со сборкой интерфейса: внешние сервисы не нужны.
Адрес — из настроек выкладки (`deploy/site.json`, поле address). Запуск: py scripts/make_qr.py
"""

from __future__ import annotations

import json
from pathlib import Path

import segno

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "apps" / "web" / "public" / "qr" / "site.svg"


def main() -> None:
    address = json.loads((ROOT / "deploy" / "site.json").read_text(encoding="utf-8"))["address"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    # тёмные модули на белом: так QR читают все камеры, в тёмной теме — тоже (белая подложка входит в картинку)
    segno.make(address, error="m").save(str(OUT), kind="svg", scale=10, border=3, dark="#111113", light="#ffffff", xmldecl=False)
    print(f"{OUT.relative_to(ROOT)} ← {address}")


if __name__ == "__main__":
    main()
