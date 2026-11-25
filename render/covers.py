"""Обложки Vice Explained (1080x1920): кадр ключевого момента + до 3 слов. Правила - Документы/Обложки.md.

Стили (выбор Тиграна - по примерам 2026-11-26):
  bar     - текст сверху на тёмно-синей плашке с наклоном, акцент голубым, рамка голубая
  block   - синий скошенный блок за текстом (как баннер), акцент белым на синем
  badge   - крупный текст + голубая «таблетка»-бейдж над ним (например TRACKER) + стрелка на объект
  giant   - 2 огромных слова на всю ширину, сверху тёмный градиент, без рамки
  split   - верх кадра затемнён синим дуотоном, текст белый с голубой обводкой, снизу кадр чистый
Запуск: python covers.py <кадр.jpg> <out.jpg> --style bar --text "LOCKED? *DO THIS*" [--badge TRACKER] [--arrow x,y]
*слово* - акцент. Текст - в зоне y 300-1000, x 90-990 (внизу Shorts закрывает название, справа - кнопки).
Результат: <out> (Instagram/Facebook/TikTok, рамка у краёв) и <out>_yt (YouTube, рамка отступает на 110 px).
"""
import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat

HERE = Path(__file__).resolve().parent
FONT = HERE / "fonts" / "LuckiestGuy-Regular.ttf"
W, H = 1080, 1920
BLUE, CYAN, NAVY, WHITE = (0, 80, 251), (0, 196, 252), (6, 22, 74), (255, 255, 255)
# Сетка профиля Instagram/TikTok показывает обложку 3:4 по центру - видно только y 240-1680 (как в Live From Vice):
# всё важное (бейдж, текст, объект, стрелка, круг) - в y 300-1640. YouTube в сетке канала срезает края сверху и
# снизу - для него отдельный файл cover_yt.jpg, рамка отступает на 110 px.
SAFE_TOP, SAFE_BOTTOM = 300, 1640
FRAMES = (("", 26), ("_yt", 110))          # суффикс файла, отступ рамки сверху/снизу


def font(size):
    return ImageFont.truetype(str(FONT), size)


def tokens(text):
    """'LOCKED? *DO THIS*' -> [(слово, акцент)]"""
    out, acc = [], False
    for w in text.split():
        start, end = w.startswith("*"), w.endswith("*")
        if start:
            acc = True
        out.append((w.strip("*"), acc))
        if end:
            acc = False
    return out


def lines_fit(toks, max_w, size, max_lines=2):
    """Разбить слова на строки и подобрать размер, чтобы каждая строка влезла в max_w."""
    while size > 60:
        f = font(size)
        lines, cur = [], []
        for t in toks:
            trial = cur + [t]
            if cur and f.getlength(" ".join(w for w, _ in trial)) > max_w:
                lines.append(cur)
                cur = [t]
            else:
                cur = trial
        lines.append(cur)
        if len(lines) <= max_lines and all(f.getlength(" ".join(w for w, _ in ln)) <= max_w for ln in lines):
            return lines, size
        size -= 6
    return [toks], 60


def draw_lines(d, lines, size, cx, y, base=WHITE, accent=CYAN, stroke=NAVY, sw=12, gap=0.92):
    f = font(size)
    for ln in lines:
        lw = f.getlength(" ".join(w for w, _ in ln))
        x = cx - lw / 2
        for w, acc in ln:
            d.text((x, y), w, font=f, fill=accent if acc else base, stroke_width=sw, stroke_fill=stroke)
            x += f.getlength(w + " ")
        y += int(size * gap)
    return y


def base_frame(src):
    im = Image.open(src).convert("RGB")
    if im.size != (W, H):
        r = max(W / im.width, H / im.height)
        im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
        im = im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width - W) // 2 + W, (im.height - H) // 2 + H))
    zone_box = (60, 1000, 1020, SAFE_BOTTOM)
    im = ImageOps.autocontrast(im, cutoff=1)          # полный диапазон яркости - видно, что происходит
    zone = ImageStat.Stat(im.convert("L").crop(zone_box)).mean[0]
    if zone < 75:                                     # тёмный кадр - поднять тени (тест 9: яркость >= 55)
        im = im.point(lambda v: int(255 * (v / 255) ** (0.4 + 0.6 * zone / 75)))
    im = im.filter(ImageFilter.UnsharpMask(radius=2.2, percent=90, threshold=2))   # лёгкая резкость, без ореолов
    return ImageEnhance.Color(im).enhance(1.18)


def gradient(im, top=0.0, h=900, color=NAVY, alpha=230):
    g = Image.new("L", (1, h))
    for y in range(h):
        g.putpixel((0, y), int(alpha * (1 - y / h) ** 1.3))
    g = g.resize((W, h))
    layer = Image.new("RGB", (W, h), color)
    im.paste(layer, (0, int(top)), g)


def frame_border(d, color=CYAN, w=14, inset_y=26):
    d.rounded_rectangle((26, inset_y, W - 26, H - inset_y), 48, outline=color, width=w)


def arrow(d, tip, tail, color=CYAN, w=34):
    d.line([tail, tip], fill=NAVY, width=w + 16)
    d.line([tail, tip], fill=color, width=w)
    ang = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    head = [tip] + [(tip[0] - 90 * math.cos(ang + s), tip[1] - 90 * math.sin(ang + s)) for s in (0.5, -0.5)]
    d.polygon(head, fill=color, outline=NAVY, width=8)


def ring(d, c, r, color=CYAN, w=14):
    d.ellipse((c[0] - r - 6, c[1] - r - 6, c[0] + r + 6, c[1] + r + 6), outline=NAVY, width=w + 12)
    d.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), outline=color, width=w)


def make(src, out, style, text, badge=None, arrow_to=None, ring_at=None, size=None):
    im = base_frame(src)
    toks = tokens(text)
    if style == "bar":
        gradient(im, h=1000)
        d = ImageDraw.Draw(im)
        lines, size = lines_fit(toks, 860, 190)
        hgt = int(size * 0.92) * len(lines) + 60
        y0 = 300
        bar = Image.new("RGBA", (W + 200, hgt), NAVY + (235,)).rotate(-3, expand=True, resample=Image.BICUBIC)
        im.paste(bar, (-100, y0 - 40), bar)
        draw_lines(d, lines, size, W / 2, y0, sw=10)
    elif style == "block":
        gradient(im, h=700, alpha=170)
        d = ImageDraw.Draw(im)
        lines, size = lines_fit(toks, 840, 200)
        hgt = int(size * 0.92) * len(lines) + 90
        y0 = 330
        blk = Image.new("RGBA", (980, hgt), BLUE + (255,))
        ImageDraw.Draw(blk).rectangle((0, 0, 979, hgt - 1), outline=WHITE, width=10)
        blk = blk.rotate(4, expand=True, resample=Image.BICUBIC)
        im.paste(blk, ((W - blk.width) // 2, y0 - 70), blk)
        draw_lines(d, lines, size, W / 2, y0, accent=(255, 230, 0), stroke=NAVY, sw=12)
    elif style == "badge":
        gradient(im, h=1050)
        d = ImageDraw.Draw(im)
        lines, size = lines_fit(toks, 920, size or 220)
        y = SAFE_TOP + 160
        if badge:
            bf = font(84)
            bw = bf.getlength(badge) + 90
            d.rounded_rectangle(((W - bw) / 2, SAFE_TOP, (W + bw) / 2, SAFE_TOP + 115), 58, fill=CYAN, outline=NAVY, width=8)
            d.text((W / 2, SAFE_TOP + 59), badge, font=bf, fill=NAVY, anchor="mm")
        y = draw_lines(d, lines, size, W / 2, y)
        if ring_at:
            x, yc, r = ring_at
            ring(d, (x, min(yc, SAFE_BOTTOM - r)), r)
        if arrow_to:
            arrow(d, (arrow_to[0], min(arrow_to[1], SAFE_BOTTOM - 40)), (W / 2 + 120, y + 40))
    elif style == "giant":
        gradient(im, h=1150, alpha=245)
        d = ImageDraw.Draw(im)
        lines, size = lines_fit(toks, 940, 300, max_lines=2)
        draw_lines(d, lines, size, W / 2, 240, sw=16, gap=0.88)
    elif style == "split":
        top = im.crop((0, 0, W, 1000)).convert("L")
        duo = Image.merge("RGB", [p.point(lambda v, c=c: int(NAVY[c] + (BLUE[c] - NAVY[c]) * v / 255)) for c, p in
                                  enumerate([top] * 3)])
        mask = Image.linear_gradient("L").rotate(180).resize((W, 1000)).point(lambda v: min(255, int(v * 1.6)))
        im.paste(duo, (0, 0), mask)
        d = ImageDraw.Draw(im)
        lines, size = lines_fit(toks, 880, 190)
        y = draw_lines(d, lines, size, W / 2, 300, base=WHITE, accent=CYAN, stroke=NAVY, sw=12)
        d.rounded_rectangle((W / 2 - 170, y + 10, W / 2 + 170, y + 34), 12, fill=CYAN)
        if badge:
            bf = font(64)
            d.text((W / 2, 230), badge, font=bf, fill=CYAN, anchor="mm", stroke_width=6, stroke_fill=NAVY)
    border = style in ("bar", "badge")
    out = Path(out)
    for suffix, inset in FRAMES:                   # cover.jpg - Instagram/Facebook/TikTok, cover_yt.jpg - YouTube
        c = im.copy()
        if border:
            frame_border(ImageDraw.Draw(c), inset_y=inset)
        c.save(out.with_name(out.stem + suffix + out.suffix), quality=92)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--style", default="bar", choices=["bar", "block", "badge", "giant", "split"])
    ap.add_argument("--text", required=True)
    ap.add_argument("--badge")
    ap.add_argument("--arrow", help="x,y - куда показывает стрелка (style badge)")
    ap.add_argument("--ring", help="x,y,r - голубой круг вокруг объекта (style badge)")
    ap.add_argument("--size", type=int, help="размер шрифта (по умолчанию стиль сам)")
    a = ap.parse_args()
    make(a.src, a.out, a.style, a.text, a.badge, tuple(map(int, a.arrow.split(","))) if a.arrow else None,
         tuple(map(int, a.ring.split(","))) if a.ring else None, a.size)


if __name__ == "__main__":
    main()
