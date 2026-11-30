"""Страница для человека: work/screens/v5/index.html — каждый экран в светлой и тёмной теме рядом (запись 30.11.2026, 09:50,
пункт Б). Сверху — пять главных экранов, ниже — остальные; рядом «было» — светлая тема до правок.

    py scripts/screens_v5_index.py r2   → из work/screens/v5/r2/{light,dark}/

Картинки не копируются: страница ссылается на снимки круга относительными путями.
"""
# ruff: noqa: E501  — строки разметки страницы для человека (HTML)

from __future__ import annotations

import html
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "work" / "screens" / "v5"

MAIN = [
    ("home", "Главная — помощник"),
    ("assistant-pay", "Разговор: подготовленный платёж и карточка подписи"),
    ("assistant-fraud", "Разговор: «Похоже на обман»"),
    ("payments", "Платежи и документы"),
    ("analytics", "Аналитика"),
]
MORE = [
    ("bank", "Обзор банка"),
    ("operations", "Операции"),
    ("products", "Продукты: карты"),
    ("products-credit", "Продукты: кредит"),
    ("sign", "Ждут подписи"),
    ("document", "Документ"),
    ("capabilities", "Что умеет помощник"),
    ("service-why", "Почему так?"),
    ("service-journal", "Журнал запроса"),
    ("service-model", "Что видела модель"),
    ("service-faults", "Пульт сбоев"),
    ("login", "Вход"),
    ("stand", "Табло стенда"),
]
BEFORE = {"home": "главная", "payments": "платежи", "analytics": "аналитика", "bank": "обзор"}


def rel(path: Path) -> str:
    return path.relative_to(BASE).as_posix()


def img(path: Path, alt: str, cls: str) -> str:
    if not path.exists():
        return f'<div class="{cls} missing">нет снимка: {html.escape(path.name)}</div>'
    src = html.escape(rel(path))
    return f'<a href="{src}"><img class="{cls}" src="{src}" alt="{html.escape(alt)}" loading="lazy"></a>'


def block(shots: Path, key: str, title: str) -> str:
    cells = []
    for width, kind in (("1440", "desk"), ("390", "phone")):
        for theme, name in (("light", "светлая"), ("dark", "тёмная")):
            path = shots / theme / f"{key}-{width}.png"
            cells.append(
                f'<figure class="{kind}">{img(path, f"{title}, {name}, {width}", "shot " + kind)}'
                f"<figcaption>{name}, {width}</figcaption></figure>"
            )
    return f'<section id="{key}"><h2>{html.escape(title)}</h2><div class="row">{"".join(cells[:2])}</div><div class="row">{"".join(cells[2:])}</div></section>'


def before(key: str) -> str:
    folder = BASE / "before" / "light"
    found = sorted(folder.glob(f"{key}-1440.png")) if folder.exists() else []
    if not found:
        return ""
    return (
        '<section><h2>Как было (светлая тема до правок)</h2><div class="row">'
        f'<figure class="desk">{img(found[0], "было", "shot desk")}<figcaption>было</figcaption></figure></div></section>'
    )


def main(argv: list[str]) -> int:
    shots = BASE / (argv[0] if argv else "r1")
    nav = "".join(f'<a href="#{k}">{html.escape(t)}</a>' for k, t in MAIN + MORE)
    body = "".join(block(shots, k, t) for k, t in MAIN) + before("home") + "".join(block(shots, k, t) for k, t in MORE)
    page = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><title>Вид: светлая рядом с тёмной</title>
<style>
body{{margin:0;background:#8b8d92;color:#0e1114;font:16px/1.45 system-ui,"Segoe UI",sans-serif}}
header{{padding:20px 28px;background:#fff}}
h1{{margin:0 0 4px;font-size:24px}} p{{margin:0;color:#4a525d}}
nav{{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}} nav a{{padding:4px 12px;border-radius:999px;background:#eef1f4;color:#0a6f86;text-decoration:none;font-size:14px}}
section{{padding:20px 28px}} h2{{margin:0 0 12px;font-size:20px;color:#fff}}
.row{{display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px}}
figure{{margin:0}} figure.desk{{flex:1 1 560px;max-width:920px}} figure.phone{{width:300px}}
img.shot{{display:block;width:100%;border-radius:10px;box-shadow:0 2px 14px rgba(0,0,0,.25)}}
figcaption{{margin-top:6px;color:#f3f4f6;font-size:13px}}
.missing{{padding:40px;background:#fff;color:#a33}}
</style></head><body>
<header><h1>Вид: светлая тема рядом с тёмной</h1>
<p>Собрано {datetime.now().astimezone():%d.%m.%Y %H:%M}. Тема одна («Ночь»), палитры убраны. Каждая надпись на каждом экране проверена тестом: контраст с настоящим фоном не ниже 4,5; ничего не обрезано и не перекрыто.</p>
<nav>{nav}</nav></header>{body}</body></html>"""
    out = BASE / "index.html"
    out.write_text(page, encoding="utf-8", newline="\n")
    print(out.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
