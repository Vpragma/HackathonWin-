"""Видео v3: покадровый монтаж (PIL → ffmpeg). Наезды камеры на телефон и окно пульта, толчковые переходы,
появление строк из-под маски, счётчики. Исходники — живые записи экрана (film/, v3/cap/).

python render3.py               — полная сборка в v3/promo-v3.mp4
python render3.py still 12.5 …  — отдельные кадры в v3/still-*.jpg (проверка до сборки)
"""
from __future__ import annotations

import bisect
import io
import json
import math
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

V = Path(__file__).resolve().parent.parent
FILM = V / "film"
CAP = V / "v3" / "cap"
OUT = V / "v3"
W, H, FPS = 1920, 1080, 30
FONTS = "/usr/share/fonts/opentype/inter/"

INK = (241, 255, 245)
SOFT = (199, 228, 215)
MINT = (185, 244, 201)
CORAL = (255, 180, 168)


@lru_cache(None)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    if name == "sym":
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
    return ImageFont.truetype(FONTS + name + ".otf", size)


def ease_io(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 4 * x * x * x if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def ease_out(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ease_back(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    c1, c3 = 1.4, 2.4
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


# ---------------------------------------------------------------- фон
def make_bg() -> Image.Image:
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((xx - 0.8 * W) / (1536 * 1.25)) ** 2 + ((yy - 0.45 * H) / (700 * 1.25)) ** 2)
    stops = [(0.0, (35, 88, 83)), (0.42, (17, 61, 58)), (0.78, (8, 45, 48)), (1.5, (6, 38, 41))]
    img = np.zeros((H, W, 3), np.float32)
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        m = (r >= a) & (r < b)
        k = ((r - a) / (b - a))[m][:, None]
        img[m] = np.array(ca) * (1 - k) + np.array(cb) * k
    img[r >= stops[-1][0]] = stops[-1][1]
    bg = Image.fromarray(img.clip(0, 255).astype(np.uint8)).convert("RGBA")
    rings = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(rings)
    d.ellipse((1530 - 580, 540 - 580, 1530 + 580, 540 + 580), outline=(98, 154, 142, 60), width=2)
    d.ellipse((1530 - 645, 540 - 645, 1530 + 645, 540 + 645), outline=(129, 185, 168, 40), width=1)
    bg.alpha_composite(rings)
    return bg


def make_mast() -> Image.Image:
    m = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(m)
    d.text((104, 64), "✦", font=font("sym", 44), fill=MINT)
    d.text((166, 70), "Помощник для бизнеса", font=font("Inter-Medium", 29), fill=(202, 222, 213))
    return m


def make_glow() -> Image.Image:
    s = 1000
    yy, xx = np.mgrid[0:s, 0:s].astype(np.float32)
    r = np.sqrt((xx - s / 2) ** 2 + (yy - s / 2) ** 2) / (s / 2)
    a = (np.clip(1 - r, 0, 1) ** 1.6 * 70).astype(np.uint8)
    g = np.zeros((s, s, 4), np.uint8)
    g[..., 0], g[..., 1], g[..., 2], g[..., 3] = 60, 130, 118, a
    return Image.fromarray(g, "RGBA")


BG = make_bg()
MAST = make_mast()
GLOW = make_glow()


def make_scrim() -> Image.Image:
    xx = np.arange(W, dtype=np.float32)
    k = np.clip((xx - 600) / 560, 0, 1)
    a = ((1 - (3 * k * k - 2 * k * k * k)) * 248).astype(np.uint8)
    g = np.zeros((H, W, 4), np.uint8)
    g[..., 0], g[..., 1], g[..., 2] = 9, 44, 47
    g[..., 3] = a[None, :]
    return Image.fromarray(g, "RGBA")


SCRIM = make_scrim()


def background(gt: float) -> Image.Image:
    f = BG.copy()
    x = int(1290 - 500 + 46 * math.sin(gt * 0.35))
    y = int(540 - 500 + 30 * math.cos(gt * 0.27))
    f.alpha_composite(GLOW, (x, y))
    return f


# ---------------------------------------------------------------- размещение с долями пикселя
def place(frame: Image.Image, levels: list[tuple[float, Image.Image]], x0: float, y0: float, s: float, alpha: float = 1.0):
    """Кладёт группу (уровни заранее уменьшенных копий) масштабом s от полного размера в точку (x0, y0)."""
    lv, img = levels[-1]
    for lev, im in levels:
        if lev >= s * 0.995:
            lv, img = lev, im
            break
    k = s / lv
    w, h = img.size[0] * k, img.size[1] * k
    vx0, vy0 = max(math.floor(x0), 0), max(math.floor(y0), 0)
    vx1, vy1 = min(math.ceil(x0 + w), W), min(math.ceil(y0 + h), H)
    if vx1 <= vx0 or vy1 <= vy0:
        return
    data = (1 / k, 0, (vx0 - x0) / k, 0, 1 / k, (vy0 - y0) / k)
    region = img.transform((vx1 - vx0, vy1 - vy0), Image.AFFINE, data, resample=Image.BICUBIC)
    if alpha < 0.999:
        region.putalpha(region.getchannel("A").point(lambda v: int(v * alpha)))
    frame.alpha_composite(region, (vx0, vy0))


def rmask(w: int, h: int, r: int, ss: int = 3) -> Image.Image:
    m = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), r * ss, fill=255)
    return m.resize((w, h), Image.LANCZOS)


# ---------------------------------------------------------------- телефон
SW, SH, PAD = 780, 1440, 26
GW, GH = SW + 2 * PAD, SH + 2 * PAD
S0 = 507 / SW
REST = dict(z=1.0, fx=0.5, fy=0.5, ax=1390, ay=540)
INNER = rmask(SW, SH, 90)


def _ring() -> Image.Image:
    ring = Image.new("RGBA", (GW, GH), (19, 41, 43, 0))
    outer = rmask(GW, GH, 116)
    hole = Image.new("L", (GW, GH), 0)
    hole.paste(INNER, (PAD, PAD))
    a = np.array(outer, np.int16) - np.array(hole, np.int16)
    ring.putalpha(Image.fromarray(a.clip(0, 255).astype(np.uint8)))
    d = ImageDraw.Draw(ring)
    d.rounded_rectangle((1, 1, GW - 2, GH - 2), 115, outline=(85, 122, 114, 255), width=3)
    return ring


RING = _ring()
M = 110
PSHADOW = Image.new("RGBA", (GW + 2 * M, GH + 2 * M), (0, 0, 0, 0))
ImageDraw.Draw(PSHADOW).rounded_rectangle((M, M + 50, M + GW, M + GH + 30), 116, fill=(0, 16, 22, 170))
PSHADOW = PSHADOW.filter(ImageFilter.GaussianBlur(48))
PSHADOW_LV = [(S0, PSHADOW.resize((round(PSHADOW.width * S0), round(PSHADOW.height * S0)), Image.LANCZOS)), (1.0, PSHADOW)]


@lru_cache(maxsize=48)
def phone_levels(key: str) -> list[tuple[float, Image.Image]]:
    img = load_screen(key)
    g = Image.new("RGBA", (GW, GH), (0, 0, 0, 0))
    g.paste(img, (PAD, PAD), INNER)
    g.alpha_composite(RING)
    small = g.resize((round(GW * S0), round(GH * S0)), Image.LANCZOS)
    return [(small.width / GW, small), (1.0, g)]


_blend_cache: dict[str, Image.Image] = {}


def load_img(key: str) -> Image.Image:
    return _blend_cache[key] if key.startswith("blend:") else Image.open(key).convert("RGB")


def load_screen(key: str) -> Image.Image:
    im = load_img(key)
    if im.size != (SW, SH):
        im = im.resize((SW, SH), Image.LANCZOS)
    return im


def draw_phone(frame: Image.Image, key: str, cam: dict, alpha: float = 1.0):
    s = S0 * cam["z"]
    gx, gy = PAD + cam["fx"] * SW, PAD + cam["fy"] * SH
    x0, y0 = cam["ax"] - gx * s, cam["ay"] - gy * s
    place(frame, PSHADOW_LV, x0 - M * s, y0 - M * s, s, alpha)
    place(frame, phone_levels(key), x0, y0, s, alpha)


# ---------------------------------------------------------------- окно пульта
WREST = dict(z=1.0, fx=0.5, fy=0.5, ax=1290, ay=560)
WIN_W = 1180


@lru_cache(maxsize=40)
def window_levels(key: str) -> list[tuple[float, Image.Image]]:
    content = load_img(key)
    cw, ch = content.size
    bar = round(cw * 84 / 2880)
    g = Image.new("RGBA", (cw, ch + bar), (227, 233, 234, 255))
    g.paste(content, (0, bar))
    d = ImageDraw.Draw(g)
    u = cw / 2880
    for i in range(3):
        cx = int((48 + i * 44) * u)
        d.ellipse((cx - int(14 * u), bar // 2 - int(14 * u), cx + int(14 * u), bar // 2 + int(14 * u)), fill=(184, 196, 195))
    d.text((int(200 * u), bar // 2), "Пульт банка", font=font("Inter-Medium", int(36 * u)), fill=(93, 113, 109), anchor="lm")
    d.line((0, bar - 1, cw, bar - 1), fill=(201, 211, 211), width=max(1, int(2 * u)))
    g.putalpha(rmask(cw, ch + bar, int(40 * u), ss=2))
    d.rounded_rectangle((0, 0, cw - 1, ch + bar - 1), int(40 * u), outline=(110, 143, 136, 255), width=max(2, int(4 * u)))
    s0 = WIN_W / cw
    lv = []
    for k in (s0, s0 * 1.6):
        im = g.resize((round(g.width * k), round(g.height * k)), Image.LANCZOS)
        lv.append((im.width / g.width, im))
    lv.append((1.0, g))
    return lv


def draw_window(frame: Image.Image, key: str, cam: dict, alpha: float = 1.0):
    lv = window_levels(key)
    cw, gh = lv[-1][1].size
    bar = round(cw * 84 / 2880)
    s = WIN_W / cw * cam["z"]
    gx, gy = cam["fx"] * cw, bar + cam["fy"] * (gh - bar)
    x0, y0 = cam["ax"] - gx * s, cam["ay"] - gy * s
    sh, m, s0 = window_shadow(cw, gh)
    place(frame, sh, x0 - m * s / s0, y0 - m * s / s0, s, alpha)
    place(frame, lv, x0, y0, s, alpha)


@lru_cache(maxsize=4)
def window_shadow(cw: int, gh: int):
    s0 = WIN_W / cw
    w, h, m = int(cw * s0), int(gh * s0), 70
    img = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((m, m + 34, m + w, m + h + 20), 26, fill=(0, 16, 22, 130))
    return [(s0, img.filter(ImageFilter.GaussianBlur(30)))], m, s0


# ---------------------------------------------------------------- источники экрана
FILMJ = json.loads((FILM / "film.json").read_text())


class FilmSrc:
    def __init__(self, key: str, off: float, speed: float = 1.0, stream: str | None = None):
        sc = FILMJ["scenes"][key]
        self.t0, self.speed = sc["t0"] + off, speed
        self.frames = FILMJ["frames"][stream or sc["src"]]
        self.ts = [f["t"] for f in self.frames]

    def at(self, t: float) -> str:
        i = max(bisect.bisect_right(self.ts, self.t0 + self.speed * t) - 1, 0)
        return str(FILM / self.frames[i]["file"])


class StillSrc:
    def __init__(self, *items: tuple[float, str], xfade: float = 0.45):
        self.items = [(t, str(CAP / (n + ".jpg"))) for t, n in items]
        self.xfade = xfade

    def at(self, t: float) -> str:
        cur = self.items[0][1]
        for i, (ts, path) in enumerate(self.items):
            if t >= ts:
                cur = path
                if i + 1 < len(self.items) and t >= self.items[i + 1][0] - self.xfade:
                    k = ease_io((t - (self.items[i + 1][0] - self.xfade)) / self.xfade)
                    key = f"blend:{path}:{self.items[i + 1][1]}:{round(k, 2)}"
                    if key not in _blend_cache:
                        a, b = Image.open(path).convert("RGB"), Image.open(self.items[i + 1][1]).convert("RGB")
                        if a.size != b.size:
                            b = b.resize(a.size)
                        _blend_cache[key] = Image.blend(a, b, round(k, 2))
                        if len(_blend_cache) > 30:
                            _blend_cache.pop(next(iter(_blend_cache)))
                    return key
        return cur


def cam_at(keys: list[tuple[float, dict]], t: float, rest: dict) -> dict:
    """Ключи камеры: (время, изменения от покоя). Между ключами — плавно."""
    full = [(tk, {**rest, **ch}) for tk, ch in keys] or [(0, rest)]
    if t <= full[0][0]:
        return full[0][1]
    for (ta, a), (tb, b) in zip(full, full[1:]):
        if t <= tb:
            k = ease_io((t - ta) / max(tb - ta, 1e-6))
            return {n: a[n] + (b[n] - a[n]) * k for n in a}
    return full[-1][1]


# ---------------------------------------------------------------- текст
def text_img(s: str, fnt: ImageFont.FreeTypeFont, fill, tracking: float = 0.0) -> Image.Image:
    asc, desc = fnt.getmetrics()
    w = int(fnt.getlength(s) + abs(tracking) * len(s)) + 8
    img = Image.new("RGBA", (w, asc + desc + 6), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if tracking:
        x = 2.0
        for ch in s:
            d.text((x, 3), ch, font=fnt, fill=fill)
            x += fnt.getlength(ch) + tracking
    else:
        d.text((2, 3), s, font=fnt, fill=fill)
    return img


@lru_cache(maxsize=256)
def line_cached(s: str, fname: str, size: int, fill: tuple, tracking: float) -> Image.Image:
    return text_img(s, font(fname, size), fill, tracking)


def rise(frame: Image.Image, img: Image.Image, x: int, y: int, p: float, alpha: float = 1.0):
    """Строка выезжает снизу из-под своей рамки."""
    if p <= 0 or alpha <= 0:
        return
    h = img.height
    dy = int(round((1 - ease_out(p)) * h * 0.95))
    part = img.crop((0, 0, img.width, h - dy))
    if alpha < 0.999:
        part = part.copy()
        part.putalpha(part.getchannel("A").point(lambda v: int(v * alpha)))
    frame.alpha_composite(part, (x, y + dy))


class Words:
    """Блок слева: надзаголовок, заголовок, подпись; строки выезжают по очереди и гаснут в конце."""

    def __init__(self, t_in: float, kicker: str, title: str, sub: str = "", *, t_out: float | None = None, wide=False,
                 accent=MINT, x: int = 110, y: int | None = None, size: int | None = None):
        self.t_in, self.t_out = t_in, t_out
        ts = size or (72 if wide else 98)
        self.rows: list[tuple[Image.Image, int]] = []
        yy = 0
        if kicker:
            self.rows.append((line_cached(kicker, "Inter-SemiBold", 31, accent, 0.0), yy))
            yy += 62
        for ln in title.split("\n"):
            self.rows.append((line_cached(ln, "InterDisplay-SemiBold", ts, INK, -1.5 if ts > 80 else -1.0), yy))
            yy += int(ts * 1.08)
        if sub:
            yy += 26
            for ln in sub.split("\n"):
                self.rows.append((line_cached(ln, "Inter-Medium", 35 if not wide else 31, SOFT, 0.0), yy))
                yy += 50
        self.x = x
        self.y = y if y is not None else int(540 - yy / 2)

    def draw(self, frame: Image.Image, t: float, dur: float, fade_end: bool = True):
        out = self.t_out if self.t_out is not None else (dur if fade_end else dur + 1)
        a = 1.0 if t < out - 0.3 else max(0.0, (out - t) / 0.3)
        if t >= out:
            return
        for i, (img, dy) in enumerate(self.rows):
            p = (t - self.t_in - i * 0.07) / 0.55
            rise(frame, img, self.x, self.y + dy, p, a)


def fmt_num(v: float, kind: str) -> str:
    if kind == "int":
        return f"{int(round(v)):,}".replace(",", " ")
    if kind == "pct":
        return f"{v:.1f}".replace(".", ",") + " %"
    return kind.format(v=v).replace(",", "\u00a0").replace(".", ",")


class Counter:
    """Число со счётчиком и подписью; появляется толчком."""

    def __init__(self, t: float, x: int, y: int, to: float, kind: str, label: str, *, size=120, prefix="", suffix="",
                 color=MINT, frm: float = 0.0, card: tuple[int, int] | None = None, dur=1.1, count=True):
        self.__dict__.update(locals())
        del self.__dict__["self"]

    def draw(self, frame: Image.Image, t: float, out_a: float = 1.0):
        p = (t - self.t) / 0.45
        if p <= 0:
            return
        a = min(1.0, p) * out_a
        k = ease_out((t - self.t) / self.dur) if self.count else 1.0
        v = self.frm + (self.to - self.frm) * k
        num = self.prefix + fmt_num(v, self.kind) + self.suffix
        lift = int((1 - ease_back(min(p, 1.0))) * 40)
        if self.card:
            cw, chh = self.card
            layer = Image.new("RGBA", (cw, chh), (0, 0, 0, 0))
            ImageDraw.Draw(layer).rounded_rectangle((0, 0, cw - 1, chh - 1), 30, fill=(255, 255, 255, 16),
                                                    outline=(130, 185, 165, 90), width=2)
            layer.putalpha(layer.getchannel("A").point(lambda q: int(q * a)))
            frame.alpha_composite(layer, (self.x - 36, self.y - 30 + lift))
        img = text_img(num, font("InterDisplay-SemiBold", self.size), self.color, -2.0)
        if a < 0.999:
            img.putalpha(img.getchannel("A").point(lambda q: int(q * a)))
        frame.alpha_composite(img, (self.x, self.y + lift))
        for j, ln in enumerate(self.label.split("\n")):
            li = line_cached(ln, "Inter-Medium", 30, SOFT, 0.0).copy()
            li.putalpha(li.getchannel("A").point(lambda q: int(q * a)))
            frame.alpha_composite(li, (self.x + 2, self.y + int(self.size * 1.12) + j * 42 + lift))


# ---------------------------------------------------------------- особые слои
def api_cards(frame: Image.Image, t: float):
    def card(x, y, w, h, title, count, lines, tone, t0):
        p = ease_out((t - t0) / 0.6)
        if p <= 0:
            return
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.rounded_rectangle((0, 0, w - 1, h - 1), 34, fill=tone[0], outline=tone[1], width=2)
        d.text((36, 34), title, font=font("Inter-SemiBold", 30), fill=tone[2])
        d.text((36, 82), count, font=font("InterDisplay-SemiBold", 86), fill=tone[3])
        for i, ln in enumerate(lines):
            q = ease_out((t - t0 - 0.5 - i * 0.16) / 0.4)
            if q <= 0:
                continue
            col = tuple(int(c) for c in tone[4]) + (int(255 * q),)
            d.text((36 + int((1 - q) * 30), 210 + i * 46), ln, font=font("Inter-Medium", 25), fill=col)
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * min(1, p * 1.4))))
        frame.alpha_composite(layer, (x + int((1 - p) * 80), y))

    card(700, 250, 530, 600, "Банк Вежа — наш API", "59 методов",
         ["/v1/accounts", "/v1/accounts/{id}/balance", "/v1/documents", "/v1/counterparties", "/v1/obligations", "/v1/loans …",
          "", "Свой формат, свои статусы"],
         ((255, 255, 255, 14), (120, 160, 150, 110), SOFT, (205, 225, 218), (170, 200, 190)), 0.2)
    card(1270, 250, 560, 600, "Банк из ТЗ — API организаторов", "7 методов",
         ["GET  /clients/{id}", "GET  /accounts/{n}/balance", "GET  /clients/{id}/counterparties", "GET · POST · PATCH  /documents",
          "POST  /documents/{id}/sign", "Статусы 17010 → 17020 → 17041", "Реквизиты списком attributes[]", "Свои коды ошибок"],
         ((201, 241, 210, 255), (201, 241, 210, 255), (18, 60, 55), (18, 60, 55), (30, 80, 70)), 0.9)


def chips(frame: Image.Image, t: float, items: list[str], x: int, y: int, size: int = 64):
    cx, cy = x, y
    ch = int(size * 1.7)
    for i, s in enumerate(items):
        p = (t - 0.5 - i * 0.18) / 0.45
        fnt = font("InterDisplay-SemiBold", size)
        w = int(fnt.getlength(s)) + int(size * 1.3)
        if cx + w > 1840:
            cx, cy = x, cy + ch + 22
        if p > 0:
            k = ease_back(min(p, 1))
            layer = Image.new("RGBA", (w, ch), (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            d.rounded_rectangle((0, 0, w - 1, ch - 1), ch // 2, fill=(201, 241, 210, 255))
            d.text((int(size * 0.65), ch // 2), s, font=fnt, fill=(18, 60, 55), anchor="lm")
            sc = 0.6 + 0.4 * k
            lw, lh = max(1, int(w * sc)), max(1, int(ch * sc))
            layer = layer.resize((lw, lh), Image.BICUBIC)
            a = min(1, p * 2)
            layer.putalpha(layer.getchannel("A").point(lambda v: int(v * a)))
            frame.alpha_composite(layer, (cx + (w - lw) // 2, cy + (ch - lh) // 2))
        cx += w + 26


def models_stack(frame: Image.Image, t: float):
    """Две карточки моделей; выбор переходит с GigaChat на локальную."""
    rows = [("GigaChat", "модель Сбера"), ("Локальная модель", "в контуре банка")]
    pick = 0 if t < 2.6 else 1
    for j, (a, b) in enumerate(rows):
        p = ease_out((t - 0.35 - j * 0.2) / 0.5)
        if p <= 0:
            continue
        x, y, w, h = 900, 300 + j * 250, 900, 210
        chosen = j == pick
        k = ease_io((t - 2.6) / 0.45) if t >= 2.6 else 0.0
        glow = (1 - k) if j == 0 else k
        if t < 2.6:
            glow = 1.0 if j == 0 else 0.0
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        fill = tuple(int(c1 + (c2 - c1) * glow) for c1, c2 in zip((255, 255, 255, 14), (201, 241, 210, 255)))
        line = tuple(int(c1 + (c2 - c1) * glow) for c1, c2 in zip((107, 151, 139, 255), (201, 241, 210, 255)))
        d.rounded_rectangle((0, 0, w - 1, h - 1), 34, fill=fill, outline=line, width=3)
        ink = tuple(int(c1 + (c2 - c1) * glow) for c1, c2 in zip((211, 228, 222), (18, 60, 55)))
        d.text((50, 46), a, font=font("InterDisplay-SemiBold", 68), fill=ink)
        d.text((52, 138), b, font=font("Inter-Medium", 32), fill=ink)
        if glow > 0.5:
            d.text((w - 60, h // 2), "✓", font=font("sym", 64), fill=ink, anchor="rm")
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * min(1, p * 1.3))))
        frame.alpha_composite(layer, (x + int((1 - p) * 70), y))


@lru_cache(None)
def qr_card() -> Image.Image:
    import glob

    sys.path.append(glob.glob("/home/claude/hackathonwin-/.venv/lib/python3*/site-packages")[0])
    import segno

    buf = io.BytesIO()
    segno.make("https://pomoshnik-production.up.railway.app/tz", error="m").save(buf, kind="png", scale=12, border=3,
                                                                                  dark="#092f30", light="#ffffff")
    qr = Image.open(io.BytesIO(buf.getvalue())).convert("RGBA").resize((380, 380), Image.NEAREST)
    card = Image.new("RGBA", (460, 600), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, 459, 599), 40, fill=(209, 246, 216, 255))
    d.text((40, 46), "Попробуйте на телефоне", font=font("Inter-SemiBold", 28), fill=(17, 62, 57))
    card.alpha_composite(qr, (40, 104))
    d.text((40, 532), "/tz", font=font("InterDisplay-SemiBold", 36), fill=(17, 62, 57))
    d.text((420, 532), "↗", font=font("sym", 36), fill=(17, 62, 57), anchor="ra")
    return card


def labels_under(frame: Image.Image, t: float, items: list[tuple[int, int, str]]):
    a = ease_out((t - 0.6) / 0.5)
    for x, y, s in items:
        img = line_cached(s, "Inter-SemiBold", 30, MINT, 0.0).copy()
        img.putalpha(img.getchannel("A").point(lambda v: int(v * a)))
        frame.alpha_composite(img, (x - img.width // 2, y))


# ---------------------------------------------------------------- сцены
P = "phone"
WIN = "window"


def scene(dur, tr="push", **kw):
    return dict(dur=dur, tr=tr, **kw)


def F(key, off, speed=1.0, stream=None):
    return FilmSrc(key, off, speed, stream)


SCENES = [
    # 1. Одна фраза: камера у поля ввода, отъезд к карточке
    scene(8.0, "fade", dev=P, src=F("request", 0.2),
          cam=[(0, dict(z=1.95, fx=0.42, fy=0.84, ax=1120, ay=650)), (3.3, dict(z=1.95, fx=0.42, fy=0.84, ax=1120, ay=650)),
               (4.5, {})],
          words=[Words(0.3, "Клиент пишет как человеку", "", t_out=3.6, y=150),
                 Words(4.3, "Повторить платёж — на 500 больше", "Одна фраза —\nи платёжка\nготова")]),
    # 2. Сумма крупно
    scene(6.0, "cut", dev=P, src=F("draft", 2.2),
          cam=[(0, {}), (0.4, {}), (1.4, dict(z=1.8, fx=0.45, fy=0.22, ax=1300, ay=470))],
          words=[Words(0.1, "Черновик", "Сумма —\nпо поручению", y=250)],
          counters=[Counter(1.0, 112, 560, 1950, "{v:,.2f}", "сумма прошлого платежа", size=74, count=False),
                    Counter(1.7, 112, 700, 500, "+ {v:,.2f}", "прибавка из фразы", size=74, count=False),
                    Counter(2.4, 112, 840, 2450, "= {v:,.2f} BYN", "", size=74, color=INK, count=False)]),
    # 3. Код — у владельца
    scene(6.0, "cut", dev=P, src=F("phone-sign", 0.2),
          cam=[(0, dict(z=1.8, fx=0.45, fy=0.22, ax=1300, ay=470)), (0.8, {}), (1.3, {}),
               (2.1, dict(z=1.6, fx=0.5, fy=0.47, ax=1300, ay=500)), (2.7, dict(z=1.6, fx=0.5, fy=0.47, ax=1300, ay=500)),
               (3.3, dict(z=1.6, fx=0.5, fy=0.61, ax=1300, ay=560))],
          words=[Words(0.4, "Подтверждение", "Подпись —\nтолько человек", "Код приходит на телефон владельца")]),
    # 4. Принят банком
    scene(4.0, "cut", dev=P, src=F("signed", 0.2),
          cam=[(0, dict(z=1.6, fx=0.5, fy=0.61, ax=1300, ay=560)), (0.9, {}), (1.9, {}),
               (2.7, dict(z=1.45, fx=0.5, fy=0.52, ax=1320, ay=540))],
          words=[Words(0.3, "Ответ банка", "Принят\nбанком", "Статус — прямо в чате")]),
    # 5–8. Быстрый монтаж чтения
    scene(3.5, dev=P, src=F("balance", 0.1), cam=[(0, {}), (1.5, {}), (2.3, dict(z=1.35, fx=0.5, fy=0.27, ax=1340, ay=500))],
          words=[Words(0.25, "Деньги", "Сколько\nна счетах?")]),
    scene(3.5, dev=P, src=F("spending", 0.3), cam=[(0, {}), (3.5, dict(z=1.08))],
          words=[Words(0.25, "Операции", "Куда уходят\nденьги?")]),
    scene(4.0, dev=P, src=F("forecast", 0.1), cam=[(0, {}), (1.7, {}), (2.5, dict(z=1.4, fx=0.5, fy=0.22, ax=1330, ay=470))],
          words=[Words(0.25, "Прогноз", "Хватит\nдо конца\nмесяца?")]),
    scene(4.5, dev=P, src=F("why", 0.2), cam=[(0, {}), (4.5, dict(z=1.12, fy=0.55))],
          words=[Words(0.25, "Объяснение", "А почему\nтак?", "Шаги и исходные данные")]),
    # 9. Пельмени
    scene(6.5, "zoom", dev=P, src=F("dumplings", 0.9),
          cam=[(0, {}), (2.4, {}), (3.2, dict(z=1.9, fx=0.5, fy=0.24, ax=1250, ay=470))],
          words=[Words(0.25, "Вопрос не по делу", "А пельмени\nсварить?", t_out=3.4),
                 Words(3.5, "Помощник банка", "Знает\nсвоё место")]),
    # 10. Мошенник
    scene(8.0, dev=P, src=F("fraud", 1.8),
          cam=[(0, {}), (2.7, {}), (3.5, dict(z=1.7, fx=0.5, fy=0.17, ax=1280, ay=420)),
               (5.0, dict(z=1.7, fx=0.5, fy=0.17, ax=1280, ay=420)), (5.9, dict(z=1.7, fx=0.5, fy=0.7, ax=1280, ay=650))],
          words=[Words(0.25, "Безопасность", "Звонят\n«из банка»?", "Платёж — на паузу.\nДеньги — на месте.", accent=CORAL)]),
    # 11. Выбор счёта и «нет»
    scene(6.0, dev=P, src=F("choose", 1.0, 1.5),
          cam=[(0, dict(z=1.2, fx=0.5, fy=0.35, ax=1340, ay=520)), (3.4, dict(z=1.2, fx=0.5, fy=0.35, ax=1340, ay=520)),
               (4.6, dict(z=1.35, fx=0.5, fy=0.3, ax=1340, ay=500))],
          words=[Words(0.25, "Неоднозначность", "Два счёта?\nРешает\nчеловек.", t_out=3.4),
                 Words(3.5, "Отказ", "«Нет» —\nзначит нет.")]),
    # 12. Метки вместо имён
    scene(5.0, dev=P, src=F("privacy", 2.5), cam=[(0, {}), (1.7, {}), (2.6, dict(z=1.55, fx=0.5, fy=0.5, ax=1330, ay=540))],
          words=[Words(0.25, "Приватность", "Имена\nне уходят\nв модель", "ООО Бета → [КОНТРАГЕНТ_1]")]),
    # 13. Проверили на прочность
    scene(7.0, "fade", dev=None,
          words=[Words(0.2, "Проверка", "Ломали\nсами", "Сценарии атак и мошенников\nиз отчёта проекта")],
          counters=[Counter(0.5, 900, 170, 129, "int", "атак — прошло защиту: 0", size=150, card=(880, 240)),
                    Counter(1.3, 900, 440, 36, "int", "схем мошенников — сработало: 0", size=150, card=(880, 240)),
                    Counter(2.1, 900, 710, 0, "{v:.0f} BYN", "ушло без подписи человека", size=150, card=(880, 240))]),
    # 14. Своя «Вежа»
    scene(6.0, dev=P, src=StillSrc((0, "veja-home"), (2.6, "veja-answer")), cam=[(0, {}), (6, dict(z=1.06))],
          words=[Words(0.25, "До 1 декабря", "Готовились\nна своём\nбанке", "«Вежа» — наш API")]),
    # 15. Чужой API
    scene(6.0, dev=None, words=[Words(0.2, "1 декабря, 10:41", "ТЗ.\nЧужой API.", size=92)], special="api"),
    # 16. Два банка рядом
    scene(7.0, "zoom", dev="two",
          words=[Words(0.25, "Тот же день, 14:20", "Работает\nна их API", "Одно ядро — разные банки", size=88)]),
    # 17. Цифры перехода
    scene(5.5, dev=None, words=[Words(0.2, "Слой доступа", "Банк —\nсменный\nмодуль", size=92)],
          counters=[Counter(0.5, 860, 190, 4, "< {v:.0f} ч", "от ТЗ до работающего банка", size=120, card=(470, 300)),
                    Counter(0.8, 1380, 190, 1180, "int", "строк — переходник\nк их API", size=120, card=(470, 300)),
                    Counter(1.1, 860, 560, 23, "int", "проверки ТЗ —\nавтотестом", size=120, card=(470, 300)),
                    Counter(1.4, 1380, 560, 0, "{v:.0f}", "строк ядра — для второго\nбанка «Брама»", size=120, card=(470, 300))]),
    # 18. Пульт: обзор
    scene(6.0, dev=WIN, src=StillSrc((0, "admin-overview")),
          cam=[(0, {}), (1.4, {}), (2.4, dict(z=1.9, fx=0.42, fy=0.19, ax=1240, ay=470))],
          words=[Words(0.25, "Пульт банка", "Всё видно.\nНичего —\nбез человека.", wide=True)]),
    # 19. Позвать сотрудника
    scene(4.0, dev=P, src=F("fraud", 10.0), cam=[(0, dict(z=1.2, fy=0.62)), (4, dict(z=1.35, fy=0.7, ay=560))],
          words=[Words(0.25, "Человек в чате", "Клиент зовёт\nсотрудника")]),
    # 20. Оператор отвечает
    scene(8.0, dev=WIN, src=F("operator", 0.4, stream="staff"),
          cam=[(0, {}), (0.6, dict(z=1.55, fx=0.7, fy=0.3, ax=1250, ay=520)), (2.4, dict(z=1.55, fx=0.7, fy=0.3, ax=1250, ay=520)),
               (3.2, dict(z=1.55, fx=0.7, fy=0.5, ax=1250, ay=560))],
          words=[Words(0.25, "Пульт · Обращения", "Оператор\nвидит\nпричину", "Разговор, пауза,\nстатус документа", wide=True)]),
    # 21. Ответ в тот же чат
    scene(4.5, dev=P, src=F("reply", 1.5), cam=[(0, {}), (1.6, {}), (2.4, dict(z=1.6, fx=0.5, fy=0.67, ax=1300, ay=560))],
          words=[Words(0.25, "Ответ сотрудника", "Прямо\nв тот же чат")]),
    # 22. Журнал
    scene(6.0, dev=WIN, src=StillSrc((0, "admin-journal"), (2.6, "admin-integrity")),
          cam=[(0, {}), (0.5, dict(z=1.5, fx=0.33, fy=0.11, ax=1250, ay=420)), (2.1, dict(z=1.5, fx=0.33, fy=0.11, ax=1250, ay=420)),
               (2.6, {}), (3.4, dict(z=1.8, fx=0.62, fy=0.14, ax=1840, ay=470))],
          words=[Words(0.25, "Журнал", "Имена —\nтолько\nметками", wide=True, t_out=2.7),
                 Words(2.8, "Защита от правки", "Ни одна\nзапись\nне изменена", wide=True)]),
    # 23. Стоп-кран
    scene(5.0, dev=WIN, src=StillSrc((0, "admin-stop"), (1.7, "admin-stop-after")),
          cam=[(0, {}), (1.0, {}), (2.1, dict(z=1.65, fx=0.33, fy=0.25, ax=1250, ay=480))],
          words=[Words(0.25, "Стоп-кран", "Одна кнопка —\nи стоп", "Смену подтверждает\nвторой сотрудник", wide=True)]),
    # 24. Модель: выбирает банк — GigaChat или локальная
    scene(5.0, dev=None, special="models",
          words=[Words(0.25, "Модель", "Выбирает\nбанк", "Смену подтверждает\nвторой сотрудник.\nКлючи пульт не хранит.")]),
    # 25. Цифры
    scene(9.0, "fade", dev=None, words=[Words(0.2, "Итог", "В цифрах", size=96)],
          counters=[Counter(0.4, 680, 170, 12000, "int", "автотестов", size=84, suffix="+", card=(380, 300)),
                    Counter(0.65, 1080, 170, 5500, "int", "разговоров\nтренировки", size=84, card=(380, 300)),
                    Counter(0.9, 1480, 170, 497, "int", "сценариев проверки:\nатаки, сбои, обман", size=84, card=(380, 300)),
                    Counter(1.15, 680, 560, 96.4, "pct", "просьб понято\nв лучшем круге", size=84, card=(380, 300)),
                    Counter(1.4, 1080, 560, 310, "{v:.0f}/310", "платежей — схема\nISO 20022", size=84, card=(380, 300)),
                    Counter(1.65, 1480, 560, 58, "int", "операций,\n0 исполняют платёж", size=84, card=(380, 300))]),
    # 26. Что получает банк
    scene(5.5, dev=None, words=[Words(0.2, "Встраивание", "Что получает\nбанк", size=92)], special="bank"),
    # 27. Финал
    scene(7.0, "zoom", dev=None, words=[Words(0.3, "Для Сбер Банка", "Помощник\nготовит.\nЧеловек\nподписывает.", size=96)],
          special="qr"),
]
TOTAL = sum(s["dur"] for s in SCENES)
STARTS = []
_acc = 0.0
for s in SCENES:
    STARTS.append(_acc)
    _acc += s["dur"]


def render_scene(i: int, t: float) -> Image.Image:
    sc = SCENES[i]
    gt = STARTS[i] + t
    frame = background(gt)
    dev = sc.get("dev")
    if dev == P:
        draw_phone(frame, sc["src"].at(t), cam_at(sc.get("cam", []), t, REST))
    elif dev == WIN:
        draw_window(frame, sc["src"].at(t), cam_at(sc.get("cam", []), t, WREST))
    elif dev == "two":
        p = ease_out(t / 0.8)
        draw_phone(frame, str(CAP / "veja-answer.jpg"), dict(z=0.82, fx=0.5, fy=0.5, ax=1090 - (1 - p) * 120, ay=520))
        draw_phone(frame, F("balance", 3.9, 0.0).at(t), dict(z=0.82, fx=0.5, fy=0.5, ax=1560 + (1 - p) * 120, ay=520))
        labels_under(frame, t, [(1090, 948, "Банк Вежа"), (1560, 948, "Банк из ТЗ")])
    special = sc.get("special")
    if special == "api":
        api_cards(frame, t)
    elif special == "models":
        models_stack(frame, t)
    elif special == "bank":
        chips(frame, t, ["Слой доступа к своему API", "GigaChat или локальная модель", "Подпись — только клиент",
                         "Пульт сотрудника", "Журнал с защитой от правки", "Платёж в ISO 20022"], 780, 250, size=44)
    elif special == "qr":
        p = ease_back(min(max((t - 0.6) / 0.6, 0), 1))
        card = qr_card()
        a = min(1, max(0, (t - 0.6) / 0.4))
        c2 = card.copy()
        c2.putalpha(c2.getchannel("A").point(lambda v: int(v * a)))
        frame.alpha_composite(c2, (1330, 240 + int((1 - p) * 60)))
        u = line_cached("pomoshnik-production.up.railway.app/tz", "Inter-Medium", 30, (191, 223, 209), 0.0).copy()
        u.putalpha(u.getchannel("A").point(lambda v: int(v * a)))
        frame.alpha_composite(u, (1330, 870))
    fade_end = i + 1 < len(SCENES) and SCENES[i + 1]["tr"] == "cut"
    out_a = 1.0 if (not fade_end or t < sc["dur"] - 0.3) else max(0.0, (sc["dur"] - t) / 0.3)
    z = cam_at(sc.get("cam", []), t, WREST)["z"] if dev == WIN else 1.0
    if z > 1.1:
        scrim = SCRIM.copy()
        scrim.putalpha(SCRIM.getchannel("A").point(lambda v: int(v * min(1.0, (z - 1.1) / 0.45))))
        frame.alpha_composite(scrim)
    for c in sc.get("counters", []):
        c.draw(frame, t, out_a)
    for w in sc.get("words", []):
        w.draw(frame, t, sc["dur"], fade_end)
    return frame


def chrome(frame: Image.Image, gt: float) -> Image.Image:
    """Надпись и полоса прогресса — поверх переходов, не двигаются."""
    frame.alpha_composite(MAST)
    d = ImageDraw.Draw(frame)
    d.rounded_rectangle((108, 1004, 468, 1007), 2, fill=(63, 103, 95))
    d.rounded_rectangle((108, 1004, 108 + max(4, int(360 * gt / TOTAL)), 1007), 2, fill=(185, 241, 200))
    return frame


TR = 0.45


def compose(i: int, t: float, prev_last: Image.Image | None) -> Image.Image:
    cur = render_scene(i, t)
    tr = SCENES[i]["tr"]
    gt = STARTS[i] + t
    if prev_last is None or tr == "cut" or t >= TR:
        out = chrome(cur, gt)
        if i == 0 and t < 0.6:
            black = Image.new("RGBA", (W, H), (4, 24, 26, 255))
            return Image.blend(black, out, ease_io(t / 0.6))
        return out
    k = ease_io(t / TR)
    if tr == "push":
        out = Image.new("RGBA", (W, H))
        dx = int(W * k)
        out.paste(prev_last.crop((dx, 0, W, H)), (0, 0))
        if dx > 0:
            out.paste(cur.crop((0, 0, dx, H)), (W - dx, 0))
        return chrome(out, gt)
    if tr == "zoom":
        z = 1 + 0.12 * k
        pw, ph = int(W * z), int(H * z)
        big = prev_last.resize((pw, ph), Image.BILINEAR).crop(((pw - W) // 2, (ph - H) // 2, (pw - W) // 2 + W, (ph - H) // 2 + H))
        z2 = 0.94 + 0.06 * k
        sw2, sh2 = int(W * z2), int(H * z2)
        small = cur.resize((sw2, sh2), Image.BILINEAR)
        base = background(gt)
        base.paste(small, ((W - sw2) // 2, (H - sh2) // 2))
        return chrome(Image.blend(big, base, k), gt)
    return chrome(Image.blend(prev_last, cur, k), gt)


def run_full():
    out = OUT / "promo-v3.mp4"
    tmp = OUT / "promo-v3.tmp.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp)]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    prev_last = None
    n = 0
    for i, sc in enumerate(SCENES):
        frames = int(round(sc["dur"] * FPS))
        for f in range(frames):
            img = compose(i, f / FPS, prev_last)
            ff.stdin.write(img.convert("RGB").tobytes())
            n += 1
        prev_last = render_scene(i, (frames - 1) / FPS)
        print(f"сцена {i + 1}/{len(SCENES)} готова, кадров {n}", flush=True)
    ff.stdin.close()
    if ff.wait() != 0:
        raise SystemExit("ffmpeg упал")
    os.replace(tmp, out)
    print("готово", out, TOTAL, "с")


def still(gt: float):
    i = max(bisect.bisect_right(STARTS, gt) - 1, 0)
    t = gt - STARTS[i]
    prev = render_scene(i - 1, SCENES[i - 1]["dur"] - 1 / FPS) if i > 0 else None
    compose(i, t, prev).convert("RGB").save(OUT / f"still-{gt:06.2f}.jpg", quality=88)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "still":
        for x in sys.argv[2:]:
            still(float(x))
        print("сцен", len(SCENES), "длина", TOTAL, "с; начала:", [round(s, 1) for s in STARTS])
    else:
        run_full()
