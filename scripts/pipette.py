"""Пипетка по образцам (docs/16-design-v3.md, шаг 1): цвета и доли с картинок design/ и наших снимков.

Для каждой картинки: фон, плитка, главный и второстепенный текст, цвет бренда, цвет прихода; разница светлоты
фона и плитки (OKLCH L) и доля первого экрана, занятая цветом бренда. Картинки — данные: только читаем пиксели.

    py scripts/pipette.py                       → таблица в work/design-v3/pipette.md
    py scripts/pipette.py work/screens/v3/try   → только эти картинки
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work" / "design-v3" / "pipette.md"
SOURCES = [
    ROOT / "design",
    ROOT / "work" / "screens" / "v2" / "dark",
    ROOT / "work" / "screens" / "v2" / "light",
    ROOT / "work" / "screens" / "v3" / "try",
]
OURS_ONLY = ("home-1440.png", "home-390.png")


def _lin(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def oklch(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = (_lin(v / 255) for v in rgb)
    l_ = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m_ = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s_ = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = (math.copysign(abs(v) ** (1 / 3), v) for v in (l_, m_, s_))
    lightness = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return lightness, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def luminance(rgb: tuple[float, float, float]) -> float:
    r, g, b = (_lin(v / 255) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def hexed(rgb: tuple[float, float, float] | None) -> str:
    if rgb is None:
        return "—"
    return "#" + "".join(f"{round(v):02x}" for v in rgb)


def ok_distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    la, ca, ha = oklch(a)
    lb, cb, hb = oklch(b)
    aa, ab = ca * math.cos(math.radians(ha)), ca * math.sin(math.radians(ha))
    ba, bbb = cb * math.cos(math.radians(hb)), cb * math.sin(math.radians(hb))
    return math.sqrt((la - lb) ** 2 + (aa - ba) ** 2 + (ab - bbb) ** 2)


@dataclass
class Bucket:
    rgb: tuple[float, float, float]
    count: int

    @property
    def lch(self) -> tuple[float, float, float]:
        return oklch(self.rgb)


@dataclass
class Reading:
    name: str
    bg: tuple | None
    tile: tuple | None
    text: tuple | None
    muted: tuple | None
    brand: tuple | None
    income: tuple | None
    tile_dl: float | None
    brand_share: float
    theme: str


def buckets(pixels: list[tuple[int, int, int]]) -> list[Bucket]:
    """Цвета по корзинам 32×32×32; цвет корзины — среднее её пикселей."""
    sums: dict[tuple[int, int, int], list[int]] = {}
    for r, g, b in pixels:
        key = (r >> 3, g >> 3, b >> 3)
        s = sums.setdefault(key, [0, 0, 0, 0])
        s[0] += r
        s[1] += g
        s[2] += b
        s[3] += 1
    out = [Bucket((s[0] / s[3], s[1] / s[3], s[2] / s[3]), s[3]) for s in sums.values()]
    return sorted(out, key=lambda x: -x.count)


def clusters(items: list[Bucket], radius: float) -> list[Bucket]:
    """Слить близкие корзины (расстояние в OKLab меньше radius): так один цвет с размытыми краями — одно пятно."""
    merged: list[Bucket] = []
    for it in items:
        for m in merged:
            if ok_distance(m.rgb, it.rgb) < radius:
                m.count += it.count
                break
        else:
            merged.append(Bucket(it.rgb, it.count))
    return sorted(merged, key=lambda x: -x.count)


def read(path: Path) -> Reading:
    img = Image.open(path).convert("RGB")
    w, h = img.size
    scale = 360 / w if w > 360 else 1
    small = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.NEAREST)
    sw, sh = small.size
    px = list(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata())
    total = len(px)
    allb = buckets(px)

    # фон: чаще всего у краёв экрана (поля слева и справа)
    margin = max(1, sw // 40)
    edge = [small.getpixel((x, y)) for y in range(sh) for x in list(range(margin)) + list(range(sw - margin, sw))]
    bg_b = clusters(buckets(edge), 0.02)[0]
    bg = bg_b.rgb
    bg_l = oklch(bg)[0]
    dark = bg_l < 0.5

    neutral = [b for b in allb if b.lch[1] < 0.045]
    big = clusters(neutral, 0.012)
    tile = None
    for b in big:
        dl = b.lch[0] - bg_l
        if ok_distance(b.rgb, bg) < 0.012 or abs(dl) > 0.16 or b.count < total * 0.03:
            continue
        tile = b.rgb
        break

    # текст: самый контрастный к фону заметный цвет; второстепенный — средний контраст
    readable = [b for b in neutral if b.count > total * 0.0015]
    text = max(readable, key=lambda b: contrast(b.rgb, bg)).rgb if readable else None
    muted = None
    if text:
        top = contrast(text, bg)
        mids = [b for b in readable if 3.0 <= contrast(b.rgb, bg) <= top * 0.72 and b.count > total * 0.001]
        if mids:
            muted = max(mids, key=lambda b: b.count).rgb

    # бренд: самое крупное насыщенное пятно; приход — зелёное пятно, если оно не бренд
    # глубокие цвета (хвоя, вино) насыщены меньше ярких: порог 0,06
    chroma = clusters([b for b in allb if b.lch[1] >= 0.06], 0.06)
    brand = chroma[0].rgb if chroma and chroma[0].count > total * 0.002 else None
    share = 0.0
    if brand:
        share = sum(b.count for b in allb if ok_distance(b.rgb, brand) < 0.07) / total
    income = None
    for c in chroma:
        hue = c.lch[2]
        if 125 <= hue <= 170 and c.count > total * 0.0005 and (brand is None or ok_distance(c.rgb, brand) > 0.07):
            income = c.rgb
            break
    tile_dl = (oklch(tile)[0] - bg_l) if tile else None
    rel = path.relative_to(ROOT).as_posix()
    return Reading(rel, bg, tile, text, muted, brand, income, tile_dl, share, "тёмная" if dark else "светлая")


def images(args: list[str]) -> list[Path]:
    roots = [ROOT / a for a in args] if args else SOURCES
    out: list[Path] = []
    for r in roots:
        if r.is_file():
            out.append(r)
            continue
        for p in sorted(r.rglob("*")):
            if p.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
                continue
            if "screens" in p.parts and p.name not in OURS_ONLY:
                continue
            if p.name in {"palettes-board.png", "ds.png"} or "annotated" in p.name:
                continue
            out.append(p)
    return out


def table(rows: list[Reading]) -> str:
    head = "| Картинка | Тема | Фон | Плитка | ΔL плитки | Текст | Второстеп. | Бренд | Доля бренда | Приход |\n"
    head += "|---|---|---|---|---|---|---|---|---|---|\n"
    lines = []
    for r in rows:
        dl = f"{r.tile_dl:+.3f}" if r.tile_dl is not None else "—"
        lines.append(
            f"| {r.name} | {r.theme} | `{hexed(r.bg)}` | `{hexed(r.tile)}` | {dl} | `{hexed(r.text)}` | "
            f"`{hexed(r.muted)}` | `{hexed(r.brand)}` | {r.brand_share * 100:.1f} % | `{hexed(r.income)}` |"
        )
    return head + "\n".join(lines) + "\n"


def summary(rows: list[Reading]) -> str:
    def stats(group: list[Reading], label: str) -> str:
        dls = [abs(r.tile_dl) for r in group if r.tile_dl is not None]
        shares = [r.brand_share * 100 for r in group]
        chroma_bg = [oklch(r.bg)[1] for r in group if r.bg]
        if not group:
            return f"- {label}: нет картинок"
        med = lambda xs: sorted(xs)[len(xs) // 2] if xs else float("nan")  # noqa: E731
        return (
            f"- {label} ({len(group)}): |ΔL| фон→плитка — медиана {med(dls):.3f}; доля бренда — медиана "
            f"{med(shares):.1f} %, максимум {max(shares):.1f} %; насыщенность фона (C) — медиана {med(chroma_bg):.4f}"
        )

    samples = [r for r in rows if r.name.startswith("design/")]
    ours_v2 = [r for r in rows if "/v2/" in r.name]
    ours_v3 = [r for r in rows if "/v3/" in r.name]
    return (
        "\n".join(
            [
                stats([r for r in samples if r.theme == "тёмная"], "образцы, тёмная"),
                stats([r for r in samples if r.theme == "светлая"], "образцы, светлая"),
                stats(ours_v2, "наши снимки v2 (до третьего круга)"),
                stats(ours_v3, "наши снимки v3 (три системы)"),
            ]
        )
        + "\n"
    )


def main(argv: list[str]) -> int:
    rows = [read(p) for p in images(argv)]
    text = "# Пипетка по образцам (scripts/pipette.py)\n\n" + table(rows) + "\n## Итог\n\n" + summary(rows)
    if not argv:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text, encoding="utf-8", newline="\n")
        print(f"записано: {OUT.relative_to(ROOT)}")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
