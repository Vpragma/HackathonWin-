"""Страница для человека: work/screens/v4/index.html (docs/17, шаг 7) — пять главных экранов, телефон и компьютер,
тёмная и светлая тема, рядом с каждым — его образец. Человек в 15:00 смотрит её первой.

    py scripts/screens_v4_index.py 5   → из work/screens/v4/r5/{dark,light}/ и образцов из design/

Картинки не копируются: страница ссылается на снимки круга и на образцы человека относительными путями.
"""
# ruff: noqa: E501  — строки разметки страницы для человека (HTML), переносить их — только хуже читать

from __future__ import annotations

import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work" / "screens" / "v4" / "index.html"
sys.path.insert(0, str(ROOT / "scripts"))

from pairs import PAIRS  # noqa: E402 — образцы те же, что у проверяющего

TITLES = {
    "home": "Главная — помощник",
    "assistant-pay": "Разговор: подготовленный платёж и карточка подписи",
    "assistant-fraud": "Разговор: «Похоже на обман»",
    "payments": "Платежи и документы",
    "analytics": "Аналитика",
}
EXTRA = {
    "stand": ("Табло стенда для жюри", "stand", ["stand-1920.png"]),
    "login": ("Вход", "other", ["login-1440.png", "login-390.png"]),
    "bank": ("Банк: обзор", "other", ["bank-1440.png", "bank-390.png"]),
    "sign": ("Подпись: очередь", "other", ["sign-1440.png", "sign-390.png"]),
}


def rel(path: Path) -> str:
    return Path("../../..").joinpath(path.relative_to(ROOT)).as_posix() if not path.is_relative_to(OUT.parent) else path.relative_to(OUT.parent).as_posix()


def img(path: Path, alt: str, cls: str) -> str:
    if not path.exists():
        return f'<div class="{cls} missing">нет снимка: {html.escape(path.name)}</div>'
    return f'<a href="{html.escape(rel(path))}"><img class="{cls}" src="{html.escape(rel(path))}" alt="{html.escape(alt)}" loading="lazy"></a>'


def section(key: str, round_dir: Path) -> str:
    phone_donor, desk_donor = PAIRS[key]
    rows = []
    for theme in ("dark", "light"):
        rows.append(
            f'<div class="row"><h3>{"Тёмная" if theme == "dark" else "Светлая"} тема</h3><div class="grid">'
            f'<figure>{img(round_dir / theme / f"{key}-1440.png", "наш экран, компьютер", "shot desk")}<figcaption>Наш экран, компьютер 1440</figcaption></figure>'
            f'<figure>{img(round_dir / theme / f"{key}-390.png", "наш экран, телефон", "shot phone")}<figcaption>Наш экран, телефон 390</figcaption></figure>'
            "</div></div>"
        )
    donors = (
        '<div class="row"><h3>Образцы (из папки design/)</h3><div class="grid">'
        f'<figure>{img(ROOT / "design" / desk_donor, "образец, компьютер", "shot desk donor")}<figcaption>Образец: {html.escape(desk_donor)}</figcaption></figure>'
        f'<figure>{img(ROOT / "design" / phone_donor, "образец, телефон", "shot phone donor")}<figcaption>Образец: {html.escape(phone_donor)}</figcaption></figure>'
        "</div></div>"
    )
    return f'<section id="{key}"><h2>{html.escape(TITLES[key])}</h2>{rows[0]}{donors}{rows[1]}</section>'


def extra(key: str) -> str:
    title, folder, names = EXTRA[key]
    figs = "".join(
        f'<figure>{img(ROOT / "work/screens/v4" / folder / "dark" / n, title, "shot " + ("phone" if n.endswith("390.png") else "desk"))}<figcaption>{html.escape(n)}</figcaption></figure>'
        for n in names
    )
    return f'<section id="{key}"><h2>{html.escape(title)}</h2><div class="grid">{figs}</div></section>'


def main(argv: list[str]) -> int:
    n = argv[0] if argv else "5"
    folder = f"r{n}" if n.isdigit() else n  # «final» — снимки после последнего круга
    label = f"круг {n}" if n.isdigit() else "итог после восьми кругов"
    round_dir = ROOT / "work" / "screens" / "v4" / folder
    reviews = sorted((ROOT / "work" / "design-v4").glob("review-*.md"))
    nav = "".join(f'<a href="#{k}">{html.escape(TITLES[k])}</a>' for k in PAIRS) + "".join(
        f'<a href="#{k}">{html.escape(EXTRA[k][0])}</a>' for k in EXTRA
    )
    body = "".join(section(k, round_dir) for k in PAIRS) + "".join(extra(k) for k in EXTRA)
    review_links = " · ".join(
        f'<a href="{html.escape(rel(p))}">{html.escape(p.stem.replace("review-", "круг "))}</a>' for p in reviews
    )
    page = f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Помощник — вид, этап 12 ({html.escape(label)})</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin: 0; background: #101012; color: #f5f6f8; font: 16px/1.5 system-ui, "Segoe UI", sans-serif; }}
  header {{ position: sticky; top: 0; z-index: 1; padding: 16px 32px; background: #101012ee; border-bottom: 1px solid #2a2a2d; }}
  h1 {{ margin: 0 0 6px; font-size: 22px; }}
  nav a {{ margin-right: 16px; color: #3fc8e4; text-decoration: none; font-size: 14px; white-space: nowrap; }}
  main {{ padding: 8px 32px 64px; }}
  section {{ padding: 24px 0; border-bottom: 1px solid #2a2a2d; }}
  h2 {{ margin: 0 0 12px; font-size: 20px; }}
  h3 {{ margin: 16px 0 8px; font-size: 14px; color: #a7acb4; font-weight: 600; }}
  .grid {{ display: flex; flex-wrap: wrap; gap: 16px; align-items: flex-start; }}
  figure {{ margin: 0; }}
  figcaption {{ margin-top: 6px; color: #a7acb4; font-size: 13px; }}
  .shot {{ display: block; border-radius: 12px; border: 1px solid #2a2a2d; background: #1c1c1e; }}
  .desk {{ width: min(880px, 100%); height: auto; }}
  .phone {{ width: 260px; height: auto; }}
  .missing {{ padding: 24px; color: #a7acb4; }}
  p.note {{ color: #a7acb4; margin: 4px 0 0; font-size: 14px; }}
</style>
</head>
<body>
<header>
  <h1>Помощник — новый вид (этап 12, {html.escape(label)})</h1>
  <nav>{nav}</nav>
  <p class="note">Вердикты проверяющих: {review_links}. Снимки — work/screens/v4/{html.escape(folder)}/; сборка страницы — py scripts/screens_v4_index.py {html.escape(n)}.</p>
</header>
<main>{body}</main>
</body>
</html>
"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(page, encoding="utf-8", newline="\n")
    print(json.dumps({"written": str(OUT.relative_to(ROOT)), "round": n}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
