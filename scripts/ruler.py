"""Линейка к пипетке (docs/17-design-v4.md, шаг 1): мерки с доноров, приведённых к ширине 390.

Для каждой картинки: тон фона и плитки (через scripts/pipette.py), плитки (прямоугольники тона плитки): отступ от
края, ширина, высота, зазоры, скругление; строки текста (по светлым пикселям): высоты строк — из них размер шрифта.
Числа приблизительные (сглаживание, иконки внутри плиток), но порядок величин и ступени шкалы — верные.

    py scripts/ruler.py                → таблица в work/design-v4/ruler.md
    py scripts/ruler.py design/IMG_0321.PNG
"""

from __future__ import annotations

import statistics
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipette import read as pipette_read  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work" / "design-v4" / "ruler.md"
DONORS = [
    "Screenshot_20261129_095815_T-Bank.jpg",
    "Screenshot_20261129_095848_T-Bank.jpg",
    "Screenshot_20261129_095834_T-Bank.jpg",
    "Screenshot_20261129_095840_T-Bank.jpg",
    "Screenshot_20261129_102157_T-Bank.jpg",
    "Screenshot_20261129_102202_T-Bank.jpg",
    "Screenshot_20261129_102210_T-Bank.jpg",
    "IMG_0317.PNG",
    "IMG_0318.PNG",
    "IMG_0320.PNG",
    "IMG_0321.PNG",
    "IMG_0323.PNG",
]
WIDTH = 390
STATUS_BAR = 44  # строка состояния телефона — не мерим


@dataclass
class Box:
    x0: int
    y0: int
    x1: int
    y1: int
    radius: int

    @property
    def w(self) -> int:
        return self.x1 - self.x0 + 1

    @property
    def h(self) -> int:
        return self.y1 - self.y0 + 1


def near(a: tuple[int, int, int], b: tuple[float, float, float], tol: float = 7.0) -> bool:
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol and abs(a[2] - b[2]) <= tol


def tiles(img: Image.Image, tile: tuple[float, float, float]) -> list[Box]:
    """Плитки: строки, где тона плитки больше половины ширины участка, склеиваются в прямоугольники."""
    w, h = img.size
    px = img.load()
    runs: list[tuple[int, int, int]] = []  # y, x0, x1 — самый длинный отрезок тона плитки в строке
    for y in range(STATUS_BAR, h):
        best = (0, 0, -1)
        start = None
        for x in range(w):
            hit = near(px[x, y], tile)
            if hit and start is None:
                start = x
            if (not hit or x == w - 1) and start is not None:
                end = x if hit else x - 1
                if end - start > best[2] - best[1]:
                    best = (y, start, end)
                start = None
        if best[2] - best[1] >= 60:
            runs.append(best)
    boxes: list[Box] = []
    for y, x0, x1 in runs:
        last = boxes[-1] if boxes else None
        if last and y == last.y1 + 1 and abs(x0 - last.x0) < 40 and abs(x1 - last.x1) < 40:
            last.y1 = y
            last.x0, last.x1 = min(last.x0, x0), max(last.x1, x1)
        else:
            boxes.append(Box(x0, y, x1, y, 0))
    out = [b for b in boxes if b.h >= 24]
    for b in out:
        # скругление: насколько отступает тон плитки в первой строке от края прямоугольника
        top = next((x for x in range(b.x0, b.x1) if near(px[x, b.y0], tile)), b.x0)
        b.radius = max(0, top - b.x0) + 2
    return out


def text_lines(img: Image.Image, bg: tuple[float, float, float]) -> list[int]:
    """Высоты строк текста: подряд идущие строки картинки, где есть светлые пиксели текста."""
    w, h = img.size
    px = img.load()
    rows = []
    for y in range(STATUS_BAR, h):
        bright = sum(1 for x in range(0, w, 1) if sum(px[x, y]) / 3 > 170)
        rows.append(bright >= 2)
    heights = []
    run = 0
    for flag in rows + [False]:
        if flag:
            run += 1
        elif run:
            if 6 <= run <= 80:
                heights.append(run)
            run = 0
    return heights


def measure(path: Path) -> dict:
    img = Image.open(path).convert("RGB")
    scale = WIDTH / img.width
    small = img.resize((WIDTH, int(img.height * scale)), Image.Resampling.LANCZOS)
    reading = pipette_read(path)
    tile = reading.tile or reading.bg
    boxes = tiles(small, tile) if reading.tile else []
    lines = text_lines(small, reading.bg)
    sizes = Counter(round(hh / 0.72) for hh in lines)  # высота заглавных и строчных ≈ 0,72 кегля
    margins = Counter(b.x0 for b in boxes)
    gaps = [b.y0 - a.y1 - 1 for a, b in zip(boxes, boxes[1:], strict=False) if 0 < b.y0 - a.y1 - 1 < 80]
    return {
        "name": path.name,
        "scale": scale,
        "bg": reading.bg,
        "tile": reading.tile,
        "text": reading.text,
        "muted": reading.muted,
        "accent": reading.brand,
        "tiles": boxes,
        "margin": margins.most_common(1)[0][0] if margins else None,
        "gap": statistics.median(gaps) if gaps else None,
        "radius": statistics.median([b.radius for b in boxes]) if boxes else None,
        "sizes": [s for s, _ in sizes.most_common(6)],
    }


def hexed(rgb) -> str:
    return "—" if rgb is None else "#" + "".join(f"{round(v):02x}" for v in rgb)


def main(argv: list[str]) -> int:
    paths = [ROOT / a for a in argv] if argv else [ROOT / "design" / n for n in DONORS]
    rows = [measure(p) for p in paths if p.exists()]
    lines = [
        "# Линейка по донорам (scripts/ruler.py), ширина 390",
        "",
        "| Донор | Фон | Плитка | Текст | Второстеп. | Акцент | Отступ от края | Зазор плиток | Скругление | "
        "Плиток | Частые кегли (по высоте строк) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        tiles_text = ", ".join(f"{b.w}×{b.h}" for b in r["tiles"][:4])
        lines.append(
            f"| {r['name']} | `{hexed(r['bg'])}` | `{hexed(r['tile'])}` | `{hexed(r['text'])}` | "
            f"`{hexed(r['muted'])}` | "
            f"`{hexed(r['accent'])}` | {r['margin'] if r['margin'] is not None else '—'} | "
            f"{r['gap'] if r['gap'] is not None else '—'} | {r['radius'] if r['radius'] is not None else '—'} | "
            f"{tiles_text or '—'} | {', '.join(map(str, r['sizes']))} |"
        )
    text = "\n".join(lines) + "\n"
    if not argv:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
