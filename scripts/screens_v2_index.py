"""Страница снимков второго вида: work/screens/v2/index.html (пункт 7.9).

Каждый экран — строкой: тёмная и светлая тема × ширины 390, 1440, 1920. Картинки — по относительным путям,
страница открывается двойным щелчком, без сервера и без сети. Запуск: `py scripts/screens_v2_index.py` после
`node apps/web/tools/shoot-v2.mjs`.
"""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "work" / "screens" / "v2"
MINSK = timezone(timedelta(hours=3))

SCREENS: list[tuple[str, str]] = [
    ("login", "Вход"),
    ("home", "Главная: помощник первым, «Ждут подписи», «Помощник заметил»"),
    ("assistant", "Помощник: пустой разговор"),
    ("assistant-pay", "Помощник: подготовленный платёж и карточка подписи"),
    ("operations-panel", "Разговор панелью поверх страницы «Операции»"),
    ("payments", "Платежи и документы"),
    ("operations", "Операции и выписка"),
    ("analytics", "Аналитика: кольцо трат, категории, по месяцам"),
    ("products", "Продукты: карты"),
    ("products-credit", "Продукты: кредит"),
    ("capabilities", "Что умеет помощник"),
    ("document", "Документ: карточка и путь"),
    ("service-why", "Служебное: «Почему так?»"),
    ("service-journal", "Служебное: журнал запроса"),
    ("service-model", "Служебное: что видела модель"),
    ("service-faults", "Служебное: пульт сбоев"),
]
THEMES = [("dark", "Тёмная"), ("light", "Светлая")]
WIDTHS = [390, 1440, 1920]

CSS = """
:root { color-scheme: light dark; --bg: #f3f3f6; --tile: #fff; --ink: #141414; --muted: #5f5f6b; --line: #e3e3ea; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #0c0c0c; --tile: #171717; --ink: #f2f2f2; --muted: #a0a0aa; --line: #2a2a2a; }
}
* { box-sizing: border-box; }
body { margin: 0; padding: 32px; background: var(--bg); color: var(--ink);
       font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
h1 { margin: 0 0 4px; font-size: 26px; }
.lead { margin: 0 0 28px; color: var(--muted); }
section { margin: 0 0 28px; padding: 20px; border: 1px solid var(--line); border-radius: 24px;
          background: var(--tile); }
h2 { margin: 0 0 14px; font-size: 18px; }
.theme { display: grid; grid-template-columns: 110px repeat(3, minmax(0, 1fr)); gap: 12px; align-items: start;
         margin-bottom: 12px; }
.theme > span { color: var(--muted); padding-top: 4px; }
figure { margin: 0; }
figure a { display: block; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
figure img { display: block; width: 100%; height: 220px; object-fit: cover; object-position: top; }
figcaption { margin-top: 4px; color: var(--muted); font-size: 13px; }
.missing { display: grid; place-items: center; height: 220px; border: 1px solid var(--line); border-radius: 12px;
           color: var(--muted); font-size: 13px; }
"""


def build() -> str:
    parts = [
        "<!doctype html>",
        '<html lang="ru">',
        '<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Снимки второго вида</title>",
        f"<style>{CSS}</style></head>",
        "<body>",
        "<h1>Снимки второго вида</h1>",
        '<p class="lead">Каждый экран — в тёмной и светлой теме на ширинах 390, 1440 и 1920 px. Нажмите на снимок, '
        "чтобы открыть его целиком. Данные — учебной заглушки на 25.11.2026. Собрано "
        f"{datetime.now(MINSK).strftime('%d.%m.%Y %H:%M')}.</p>",
    ]
    for key, title in SCREENS:
        parts.append(f"<section><h2>{html.escape(title)}</h2>")
        for theme, theme_title in THEMES:
            parts.append(f'<div class="theme"><span>{theme_title}</span>')
            for width in WIDTHS:
                rel = f"{theme}/{key}-{width}.png"
                caption = f"{width} px"
                if (BASE / rel).exists():
                    alt = html.escape(f"{title} — {theme_title.lower()} тема, {width} px")
                    parts.append(
                        f'<figure><a href="{rel}"><img src="{rel}" alt="{alt}" loading="lazy"></a>'
                        f"<figcaption>{caption}</figcaption></figure>"
                    )
                else:
                    parts.append(
                        f'<figure><div class="missing">нет снимка</div><figcaption>{caption}</figcaption></figure>'
                    )
            parts.append("</div>")
        parts.append("</section>")
    parts += ["</body>", "</html>", ""]
    return "\n".join(parts)


def main() -> int:
    out = BASE / "index.html"
    out.write_text(build(), encoding="utf-8", newline="\n")
    missing = [
        f"{t}/{k}-{w}"
        for k, _ in SCREENS
        for t, _ in THEMES
        for w in WIDTHS
        if not (BASE / f"{t}/{k}-{w}.png").exists()
    ]
    print(f"страница снимков: {out.relative_to(ROOT)}; нет снимков: {len(missing)}")
    for m in missing:
        print("  нет", m)
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
