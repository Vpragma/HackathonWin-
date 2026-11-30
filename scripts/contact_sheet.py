"""Все пять главных экранов на одном листе — для второго проверяющего последнего круга (docs/17, шаг 6): он смотрит
экраны сразу и отвечает, выглядят ли они одним продуктом.

    py scripts/contact_sheet.py 8        → work/design-v4/sheet-8-phone.png и sheet-8-desktop.png из r8/dark/
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCREENS = ["home", "assistant-pay", "assistant-fraud", "payments", "analytics"]
BG = (24, 24, 27)


def fit_h(img: Image.Image, height: int) -> Image.Image:
    return img.resize((round(img.width * height / img.height), height), Image.Resampling.LANCZOS)


def fit_w(img: Image.Image, width: int) -> Image.Image:
    return img.resize((width, round(img.height * width / img.width)), Image.Resampling.LANCZOS)


def sheet_phone(shots: Path, out: Path) -> None:
    tiles = [fit_h(Image.open(shots / f"{s}-390.png").convert("RGB"), 1400) for s in SCREENS]
    gap = 24
    w = sum(t.width for t in tiles) + gap * (len(tiles) + 1)
    canvas = Image.new("RGB", (w, 1400 + 2 * gap), BG)
    x = gap
    for t in tiles:
        canvas.paste(t, (x, gap))
        x += t.width + gap
    canvas.save(out, optimize=True)


def sheet_desktop(shots: Path, out: Path) -> None:
    tiles = [fit_w(Image.open(shots / f"{s}-1440.png").convert("RGB"), 1200) for s in SCREENS]
    gap = 24
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    th = max(t.height for t in tiles)
    canvas = Image.new("RGB", (cols * 1200 + (cols + 1) * gap, rows * th + (rows + 1) * gap), BG)
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        canvas.paste(t, (gap + c * (1200 + gap), gap + r * (th + gap)))
    canvas.save(out, optimize=True)


def main(argv: list[str]) -> int:
    n = argv[0] if argv else "8"
    theme = argv[1] if len(argv) > 1 else "dark"
    shots = ROOT / "work" / "screens" / "v4" / f"r{n}" / theme
    out_dir = ROOT / "work" / "design-v4"
    suffix = "" if theme == "dark" else f"-{theme}"
    sheet_phone(shots, out_dir / f"sheet-{n}{suffix}-phone.png")
    sheet_desktop(shots, out_dir / f"sheet-{n}{suffix}-desktop.png")
    print(f"work/design-v4/sheet-{n}{suffix}-phone.png")
    print(f"work/design-v4/sheet-{n}{suffix}-desktop.png")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
