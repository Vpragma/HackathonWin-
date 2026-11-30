"""Пары «донор — наш экран» для проверяющего (docs/17-design-v4.md, шаг 6): в одном масштабе, рядом.

    py scripts/pairs.py 1        → work/design-v4/pairs-1/*.png из work/screens/v4/r1/dark/
    py scripts/pairs.py 5 light  → work/design-v4/pairs-5-light/*.png из work/screens/v4/r5/light/
    py scripts/pairs.py v5:1 light → work/design-v5/pairs-1-light/*.png из work/screens/v5/r1/light/
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
D = ROOT / "design"
PHONE_H = 1600  # высота пары для телефона, пикселей
DESK_H = 900

# экран → (донор телефона, донор компьютера)
PAIRS = {
    "home": ("Screenshot_20261129_095815_T-Bank.jpg", "ai/gemini-web-dark.png"),
    "assistant-pay": ("Screenshot_20261129_095848_T-Bank.jpg", "ai/claude-desktop-light.png"),
    "assistant-fraud": ("Screenshot_20261129_095848_T-Bank.jpg", "ai/claude-desktop-light.png"),
    "payments": ("Screenshot_20261129_095834_T-Bank.jpg", "IMG_0321.PNG"),
    "analytics": ("Screenshot_20261129_102202_T-Bank.jpg", "Screenshot_20261129_102210_T-Bank.jpg"),
}


def fit(img: Image.Image, height: int) -> Image.Image:
    w = round(img.width * height / img.height)
    return img.resize((w, height), Image.Resampling.LANCZOS)


def pair(left: Path, right: Path, out: Path, height: int) -> None:
    a = fit(Image.open(left).convert("RGB"), height)
    b = fit(Image.open(right).convert("RGB"), height)
    gap = 24
    canvas = Image.new("RGB", (a.width + gap + b.width, height + 40), (40, 40, 40))
    canvas.paste(a, (0, 40))
    canvas.paste(b, (a.width + gap, 40))
    draw = ImageDraw.Draw(canvas)
    draw.text((8, 12), "SAMPLE", fill=(230, 230, 230))  # шрифт PIL по умолчанию без кириллицы
    draw.text((a.width + gap + 8, 12), "OURS", fill=(230, 230, 230))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, optimize=True)


def main(argv: list[str]) -> int:
    n = argv[0] if argv else "1"
    theme = argv[1] if len(argv) > 1 else "dark"  # light — пары светлой темы (12.8): work/design-v4/pairs-N-light/
    round_, n = (n.split(":", 1) if ":" in n else ("v4", n))  # «v5:1» — пятый круг вида: work/design-v5/
    shots = ROOT / "work" / "screens" / round_ / f"r{n}" / theme
    out = ROOT / "work" / f"design-{round_}" / (f"pairs-{n}" if theme == "dark" else f"pairs-{n}-{theme}")
    made = []
    for screen, (phone, desk) in PAIRS.items():
        ours_phone = shots / f"{screen}-390.png"
        ours_desk = shots / f"{screen}-1440.png"
        if ours_phone.exists():
            pair(D / phone, ours_phone, out / f"{screen}-phone.png", PHONE_H)
            made.append(out / f"{screen}-phone.png")
        if ours_desk.exists():
            donor = D / desk
            with Image.open(donor) as probe:
                wide = probe.width > probe.height
            pair(donor, ours_desk, out / f"{screen}-desktop.png", DESK_H if wide else PHONE_H)
            made.append(out / f"{screen}-desktop.png")
    for m in made:
        print(m.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
