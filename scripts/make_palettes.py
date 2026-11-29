"""Три цветовые системы (docs/16-design-v3.md, шаг 2): A «Ультрамарин», B «Пуща», C «Вишня» в двух темах.

Отправные значения — из docs/16 и доски work/design-v3/palettes-board.png; всё остальное выводится в OKLCH:
нейтральные с лёгким оттенком бренда (насыщенность 0,01–0,02), приход, предупреждение, ошибка — под светлоту темы,
палитра категорий — восемь цветов одной светлоты и насыщенности, оттенки по кругу от оттенка бренда.

Пары «текст — фон» проверяются здесь же на AA (4,5 : 1; рамки, графики и фокус — 3 : 1). Не прошла — скрипт
падает, файл не пишется. Тот же расчёт повторяет тест интерфейса src/design/palettes.test.ts.

    .venv/Scripts/python.exe scripts/make_palettes.py      → apps/web/src/design/palettes.css
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "apps" / "web" / "src" / "design" / "palettes.css"


# ------------------------------------------------------------------ цвет: sRGB ↔ OKLCH, контраст WCAG


def _to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _to_srgb(c: float) -> float:
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def hex_rgb(value: str) -> tuple[float, float, float]:
    v = value.lstrip("#")
    return tuple(int(v[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def rgb_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{round(max(0.0, min(1.0, c)) * 255):02x}" for c in rgb)


def oklch_to_rgb(lightness: float, chroma: float, hue: float) -> tuple[float, float, float] | None:
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    r = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
    g = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
    bl = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
    if min(r, g, bl) < -1e-4 or max(r, g, bl) > 1 + 1e-4:
        return None
    return (_to_srgb(max(r, 0)), _to_srgb(max(g, 0)), _to_srgb(max(bl, 0)))


def oklch(lightness: float, chroma: float, hue: float) -> str:
    """Цвет OKLCH → #rrggbb; вне охвата sRGB насыщенность уменьшается, светлота и оттенок держатся."""
    c = chroma
    while c >= 0:
        rgb = oklch_to_rgb(lightness, c, hue)
        if rgb is not None:
            return rgb_hex(rgb)
        c -= 0.002
    return rgb_hex(oklch_to_rgb(lightness, 0, hue) or (0, 0, 0))


def rgb_oklch(value: str) -> tuple[float, float, float]:
    r, g, b = (_to_linear(c) for c in hex_rgb(value))
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    lightness = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return lightness, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def luminance(value: str) -> float:
    r, g, b = (_to_linear(c) for c in hex_rgb(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg: str, bg: str) -> float:
    a, b = luminance(fg), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


# ------------------------------------------------------------------ системы


@dataclass
class Theme:
    field: str
    on_field: str
    on_field_muted: str
    bg: str
    surface: str
    raised: str
    line: str
    text: str
    muted: str
    primary: str
    on_primary: str
    attention: str
    hue: float  # оттенок бренда: от него — нейтральные и категории
    tint: float = 0.014  # насыщенность нейтральных (OKLCH C); 0 — чистый серый, как у доноров docs/17
    cat_lc: tuple[float, float] | None = None  # светлота и насыщенность категорий, если не по умолчанию
    slot_hues: tuple[float, ...] | None = None  # свои оттенки восьми мест категорий (у «v» — без бирюзы и лайма)
    # своя светлота и насыщенность у каждого места: категории — ступени одного цвета (круг 3 этапа 12: «у образцов
    # кольцо — один бирюзовый со свечением, у нас четыре несвязанных цвета»)
    slot_lc: tuple[tuple[float, float], ...] | None = None
    income_text: bool = False  # доход на графиках — цветом текста (белая линия, как у образца), а не зелёным


@dataclass
class System:
    key: str
    title: str
    dark: Theme
    light: Theme


SYSTEMS = [
    System(
        "a",
        "Ультрамарин",
        dark=Theme(
            "#1b3fd0",
            "#ffffff",
            "#c9d3ff",
            "#090c14",
            "#111624",
            "#1a2133",
            "#232b40",
            "#edf0f7",
            "#9aa4bc",
            "#3558e6",
            "#ffffff",
            "#ffc857",
            255,
        ),  # fmt: skip
        light=Theme(
            "#1b3fd0",
            "#ffffff",
            "#c9d3ff",
            "#eef1f7",
            "#ffffff",
            "#f4f6fb",
            "#dde2ee",
            "#0b1024",
            "#56607a",
            "#1b3fd0",
            "#ffffff",
            "#b7791f",
            255,
        ),  # fmt: skip
    ),
    System(
        "b",
        "Пуща",
        dark=Theme(
            "#0e4a3b",
            "#f4f0e3",
            "#b9cfc5",
            "#0a0f0d",
            "#111815",
            "#19221e",
            "#232e29",
            "#eef2ec",
            "#9daaa2",
            "#f4f0e3",
            "#0b2a22",
            "#f0b24a",
            165,
        ),  # fmt: skip
        light=Theme(
            "#0e4a3b",
            "#f4f0e3",
            "#b9cfc5",
            "#eef2ed",
            "#ffffff",
            "#f4f7f3",
            "#dce3db",
            "#0b1712",
            "#55635b",
            "#0e4a3b",
            "#f4f0e3",
            "#a86400",
            165,
        ),  # fmt: skip
    ),
    System(
        "c",
        "Вишня",
        dark=Theme(
            "#6b1433",
            "#fbeff2",
            "#e3b9c6",
            "#0e0b0c",
            "#171314",
            "#201a1c",
            "#2c2427",
            "#f4eeef",
            "#afa2a6",
            "#f6ecea",
            "#3a0a1c",
            "#f2b05a",
            5,
        ),  # fmt: skip
        light=Theme(
            "#6b1433",
            "#fbeff2",
            "#e3b9c6",
            "#f4f1f1",
            "#ffffff",
            "#f8f5f5",
            "#e6dfe0",
            "#170c10",
            "#66585c",
            "#6b1433",
            "#fbeff2",
            "#a86400",
            5,
        ),  # fmt: skip
    ),
]
# Четвёртый круг (docs/17-design-v4.md): тона сняты пипеткой с доноров человека — почти чёрный нейтральный фон,
# тёмно-серые плитки, светлый текст, один яркий акцент. Акцент выбирает проверяющий из вариантов ACCENTS.
SYSTEMS.append(
    System(
        "v",
        "Ночь",
        dark=Theme("#232326", "#f5f6f8", "#a7acb4", "#101012", "#1c1c1e", "#2a2a2d", "#2c2c2f", "#f5f6f8", "#9399a2",
                   "#3fc8e4", "#03222b", "#ffc53d", 250, tint=0.0, cat_lc=(0.75, 0.14),
                   slot_hues=(225, 240, 255, 192, 200, 212, 248, 232),
                   slot_lc=((0.88, 0.06), (0.70, 0.11), (0.60, 0.11), (0.74, 0.10), (0.66, 0.09), (0.84, 0.12),
                            (0.80, 0.08), (0.60, 0.08)), income_text=True),
        light=Theme("#232326", "#f5f6f8", "#a7acb4", "#f2f3f5", "#ffffff", "#f7f7f8", "#e4e5e8", "#111113", "#5f6670",
                    "#1f1f22", "#ffffff", "#a86400", 250, tint=0.0, cat_lc=(0.6, 0.15),
                    slot_hues=(225, 240, 255, 192, 200, 212, 248, 232),
                    slot_lc=((0.40, 0.08), (0.50, 0.11), (0.60, 0.10), (0.55, 0.10), (0.64, 0.08), (0.47, 0.12),
                             (0.57, 0.09), (0.65, 0.07)), income_text=True),
    )
)  # fmt: skip
DEFAULT = "v"

# Варианты акцента системы «v»: кнопка, ссылки, выбранное (docs/17, шаг 3). Текст на кнопке — по контрасту.
ACCENTS = {
    "amber": ("#ffc53d", "#1d1500", "#b8860b"),  # (тёмная тема, текст на нём, светлая тема)
    "orange": ("#ff9a3c", "#1f0e00", "#b35300"),
    "blue": ("#5b95ff", "#04122e", "#2f6fec"),
    "cyan": ("#3fc8e4", "#03222b", "#0e7f97"),
}
DEFAULT_ACCENT = "cyan"  # выбрал проверяющий (work/design-v4/choice.md): чище всех на чёрном и «умный помощник»


# Категории: восемь мест по кругу от оттенка бренда; категория → место постоянное
SLOTS = {
    # те, что встречаются вместе на одном графике (поставщики, аренда, налоги, зарплата; поездки, топливо,
    # продукты, кафе), стоят на разных местах; делят место только редкие пары из разных разделов
    "suppliers": 0,
    "rent": 1,
    "taxes": 2,
    "ads": 2,
    "fuel": 3,
    "telecom": 3,
    "groceries": 4,
    "transport": 4,
    "travel": 5,
    "credit": 5,
    "salary": 6,
    "cafe": 7,
    "cash": 7,
}
NEUTRAL_CATS = ("fees", "other", "none", "transfer")


@dataclass
class Out:
    tokens: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    def need(self, fg: str, bg: str, minimum: float, what: str) -> None:
        ratio = contrast(self.tokens[fg], self.tokens[bg])
        if ratio + 1e-9 < minimum:
            self.problems.append(f"{what}: {fg} на {bg} = {ratio:.2f} < {minimum}")


def _fit(lightness: float, chroma: float, hue: float, bg: str, minimum: float, step: float) -> str:
    """Подвинуть светлоту, пока цвет не наберёт контраст к фону (step < 0 — темнее, > 0 — светлее)."""
    value = oklch(lightness, chroma, hue)
    for _ in range(60):
        if contrast(value, bg) >= minimum:
            return value
        lightness = max(0.0, min(1.0, lightness + step))
        value = oklch(lightness, chroma, hue)
    return value


def build(theme: Theme, dark: bool) -> Out:
    out = Out()
    t = out.tokens
    h = theme.hue
    tint = theme.tint  # нейтральные: лёгкий оттенок бренда (у «v» — чистый серый)
    surf_l = rgb_oklch(theme.surface)[0]

    t["color-bg"] = theme.bg
    t["color-surface"] = theme.surface
    t["color-surface-raised"] = theme.raised
    sunken_l = (rgb_oklch(theme.bg)[0] + surf_l) / 2
    t["color-surface-sunken"] = oklch(sunken_l, tint, h) if dark else theme.bg
    t["color-surface-overlay"] = theme.raised if dark else theme.surface
    t["color-text"] = theme.text
    t["color-text-muted"] = theme.muted
    ml, mc, mh = rgb_oklch(theme.muted)
    t["color-text-subtle"] = _fit(ml - 0.06 if dark else ml + 0.06, mc, mh, theme.surface, 4.6, 0.01 if dark else -0.01)
    t["color-text-inverse"] = theme.bg
    t["color-border"] = theme.line
    t["tile-border"] = "transparent" if dark else theme.line
    t["color-border-strong"] = _fit(0.5 if dark else 0.62, tint * 1.4, h, theme.surface, 3.05, 0.01 if dark else -0.01)
    t["color-focus"] = theme.text
    t["color-link"] = theme.text
    t["color-disabled"] = _fit(0.48 if dark else 0.66, tint, h, theme.surface, 1.8, 0.0)
    t["color-disabled-surface"] = theme.raised

    # главная кнопка — одна на экран
    t["color-brand"] = theme.primary
    pl, pc, ph = rgb_oklch(theme.primary)
    t["color-brand-strong"] = oklch(pl - 0.06 if pl > 0.6 else pl + 0.06, pc, ph)
    t["color-on-brand"] = theme.on_primary
    t["color-brand-text"] = theme.text
    t["color-brand-surface"] = theme.raised
    t["color-brand-border"] = theme.line

    # поле бренда: блок счёта, вход, карта банка, «Подписываете вы»
    t["color-field"] = theme.field
    fl, fc, fh = rgb_oklch(theme.field)
    t["color-field-raised"] = oklch(fl + 0.06, fc * 0.92, fh)
    t["color-field-line"] = oklch(fl + 0.2, fc * 0.6, fh)
    t["color-on-field"] = theme.on_field
    t["color-on-field-muted"] = theme.on_field_muted
    t["color-night"] = theme.field
    t["color-night-raised"] = t["color-field-raised"]
    t["color-night-border"] = t["color-field-line"]
    t["color-on-night"] = theme.on_field
    t["color-on-night-muted"] = theme.on_field_muted

    # «нужны вы» — янтарный, не цвет бренда
    al, ac, ah = rgb_oklch(theme.attention)
    t["color-signal"] = theme.attention
    t["color-signal-strong"] = oklch(al + (0.04 if dark else -0.04), ac, ah)
    t["color-signal-bright"] = theme.primary  # кнопка подписи — та же главная кнопка
    t["color-signal-bright-strong"] = t["color-brand-strong"]
    t["color-on-signal"] = theme.on_primary
    t["color-attention"] = theme.attention
    # текст на янтарном счётчике: белый, если держит AA, иначе тёмный того же оттенка
    dark_ink = oklch(0.22, 0.05, ah)
    t["color-on-attention"] = "#ffffff" if not dark and contrast("#ffffff", theme.attention) >= 4.5 else dark_ink
    t["color-signal-surface"] = oklch(0.27 if dark else 0.96, 0.05 if dark else 0.04, ah)
    t["color-signal-border"] = oklch(0.42 if dark else 0.84, 0.08, ah)
    t["color-on-night-signal"] = oklch(0.86, 0.13, ah)
    t["color-on-night-signal-surface"] = oklch(fl + 0.1, 0.06, ah)
    t["color-on-night-danger"] = oklch(0.86, 0.09, 25)

    # тона: под светлоту темы
    tones = {
        "ok": (150, 0.78, 0.15, 0.52, 0.14),
        "success": (150, 0.78, 0.15, 0.52, 0.14),
        "warn": (75, 0.82, 0.13, 0.56, 0.12),
        "danger": (27, 0.72, 0.16, 0.52, 0.18),
        "info": (h if abs((h - 255 + 180) % 360 - 180) < 60 else 250, 0.76, 0.11, 0.50, 0.14),
    }
    for name, (hue, ld, cd, ll, cl) in tones.items():
        base = _fit(ld, cd, hue, theme.surface, 4.6, 0.01) if dark else _fit(ll, cl, hue, theme.surface, 4.6, -0.01)
        t[f"color-{name}"] = base
        t[f"color-{name}-surface"] = oklch(0.26 if dark else 0.955, 0.045 if dark else 0.035, hue)
    t["color-neutral"] = _fit(0.72 if dark else 0.5, tint * 1.5, h, theme.surface, 4.6, 0.01 if dark else -0.01)
    t["color-neutral-surface"] = theme.raised

    # кто подготовил / кто подписал / откуда цифра
    t["color-agent"] = t["color-text-muted"]
    t["color-agent-surface"] = theme.raised
    t["color-human"] = theme.text
    t["color-human-surface"] = theme.raised
    t["color-on-human"] = theme.text
    t["color-source"] = t["color-border-strong"]
    t["color-source-surface"] = t["color-signal-surface"]

    # категории: восемь оттенков по кругу от бренда, одна светлота и насыщенность
    cat_l, cat_c = theme.cat_lc or ((0.76, 0.115) if dark else (0.6, 0.125))
    base_l = cat_l
    for name, slot in SLOTS.items():
        hue = theme.slot_hues[slot] if theme.slot_hues else (h + slot * 45) % 360
        if theme.slot_lc:
            cat_l, cat_c = theme.slot_lc[slot]
        t[f"cat-{name}"] = oklch(cat_l, cat_c, hue)
        if dark:
            ink = _fit(cat_l + 0.06, cat_c, hue, theme.surface, 4.6, 0.01)
        else:
            ink = _fit(0.5, cat_c, hue, "#ffffff", 4.6, -0.01)
        t[f"cat-{name}-ink"] = ink
        t[f"cat-{name}-surface"] = oklch(0.28 if dark else 0.95, 0.05 if dark else 0.035, hue)
    for name in NEUTRAL_CATS:
        t[f"cat-{name}"] = oklch(base_l - 0.08, 0.02, h)
        t[f"cat-{name}-ink"] = t["color-text-muted"]
        t[f"cat-{name}-surface"] = theme.raised
    t["cat-income"] = t["color-text"] if theme.income_text else t["color-ok"]
    t["cat-income-ink"] = t["color-text"] if theme.income_text else t["color-ok"]
    t["cat-income-surface"] = t["color-ok-surface"]

    # проверка: текст — 4,5 : 1, крупный текст и графика — 3 : 1
    for bg in ("color-bg", "color-surface", "color-surface-raised"):
        out.need("color-text", bg, 4.5, "текст")
    out.need("color-text-muted", "color-surface", 4.5, "второстепенный текст")
    out.need("color-text-subtle", "color-surface", 4.5, "тихий текст")
    out.need("color-on-brand", "color-brand", 4.5, "текст на главной кнопке")
    out.need("color-on-field", "color-field", 4.5, "текст на поле бренда")
    out.need("color-on-field-muted", "color-field", 4.5, "тихий текст на поле бренда")
    out.need("color-on-attention", "color-attention", 4.5, "счётчик «нужны вы»")
    out.need("color-attention", "color-surface", 3.0, "знак «нужны вы» на плитке")
    out.need("color-border-strong", "color-surface", 3.0, "рамка поля")
    out.need("color-focus", "color-bg", 3.0, "фокус")
    out.need("color-brand", "color-surface", 3.0, "главная кнопка на плитке")
    for name in ("ok", "warn", "danger", "info"):
        out.need(f"color-{name}", "color-surface", 4.5, f"тон {name}")
    for name in SLOTS:
        out.need(f"cat-{name}", "color-surface", 3.0, f"категория {name}")
        out.need(f"cat-{name}-ink", f"cat-{name}-surface", 4.5, f"значок категории {name}")
    return out


def css() -> tuple[str, list[str]]:
    lines = [
        "/*",
        " * Три цветовые системы (docs/16-design-v3.md, шаг 2) — файл собирает scripts/make_palettes.py,",
        " * руками не правится.",
        " * Система — атрибут data-palette на <html> (a | b | c), тема — data-theme. Без data-palette — «Вишня».",
        " * Все пары «текст — фон» проверены на AA при сборке и тестом src/design/palettes.test.ts.",
        " */",
        "",
    ]
    problems: list[str] = []
    # образцы систем для пункта «Палитра»: видны в любой системе, поэтому — отдельные постоянные имена
    lines.append("/* Образцы систем для пункта «Палитра» в меню профиля */")
    lines.append(":root {")
    for sys_ in SYSTEMS:
        lines.append(f"  --swatch-{sys_.key}: {sys_.dark.field};")
    lines.append("}")
    lines.append("")
    for sys_ in SYSTEMS:
        for theme_name, theme in (("dark", sys_.dark), ("light", sys_.light)):
            out = build(theme, theme_name == "dark")
            problems += [f"{sys_.key}/{theme_name}: {p}" for p in out.problems]
            selector = f':root[data-palette="{sys_.key}"][data-theme="{theme_name}"]'
            if sys_.key == DEFAULT:
                selector = f':root[data-theme="{theme_name}"],\n' + selector
            lines.append(f"/* {sys_.key.upper()} «{sys_.title}» — {'тёмная' if theme_name == 'dark' else 'светлая'} */")
            lines.append(selector + " {")
            for key, value in out.tokens.items():
                lines.append(f"  --{key}: {value};")
            lines.append("}")
            lines.append("")
    lines += accent_blocks(problems)
    return "\n".join(lines), problems


def accent_blocks(problems: list[str]) -> list[str]:
    """Акцент системы «v»: только токены главной кнопки и выбранного; остальное — от системы."""
    out = ["/* Система «v»: варианты акцента (?accent=amber|orange|blue|cyan) — выбирает проверяющий */"]
    v = next(x for x in SYSTEMS if x.key == "v")
    for name, (dark_hex, ink, light_hex) in ACCENTS.items():
        for theme_name, theme, hexv in (("dark", v.dark, dark_hex), ("light", v.light, light_hex)):
            dark = theme_name == "dark"
            on = ink if contrast(ink, hexv) >= 4.5 else "#ffffff"
            for fg, bg, minimum, what in ((on, hexv, 4.5, "текст на кнопке"), (hexv, theme.surface, 3.0, "акцент на плитке")):
                if contrast(fg, bg) + 1e-9 < minimum:
                    problems.append(f"v/{theme_name}/{name}: {what} {contrast(fg, bg):.2f} < {minimum}")
            l_, c_, h_ = rgb_oklch(hexv)
            strong = oklch(l_ - 0.06 if l_ > 0.6 else l_ + 0.06, c_, h_)
            text = hexv if dark else _fit(l_, c_, h_, theme.surface, 4.6, -0.01)
            sel = f':root[data-palette="v"][data-accent="{name}"][data-theme="{theme_name}"]'
            if name == DEFAULT_ACCENT:
                sel = f':root[data-palette="v"]:not([data-accent])[data-theme="{theme_name}"],\n' + sel
                if theme_name == "dark":
                    sel = f':root:not([data-palette]):not([data-accent])[data-theme="dark"],\n' + sel
            out += [sel + " {", f"  --color-brand: {hexv};", f"  --color-brand-strong: {strong};",
                    f"  --color-on-brand: {on};", f"  --color-signal-bright: {hexv};",
                    f"  --color-signal-bright-strong: {strong};", f"  --color-on-signal: {on};",
                    f"  --color-accent: {hexv};", f"  --color-accent-text: {text};",
                    f"  --color-accent-soft: color-mix(in oklab, {hexv} 16%, transparent);", "}", ""]  # fmt: skip
    return out


def main() -> int:
    text, problems = css()
    if problems:
        print("контраст не прошёл:")
        for p in problems:
            print("  " + p)
        return 1
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"записано: {OUT.relative_to(ROOT)}; систем {len(SYSTEMS)}, тем 2, все пары прошли AA")
    return 0


if __name__ == "__main__":
    sys.exit(main())
